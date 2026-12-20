"""Приём фактов с поля: пакет телефона командой push и отметки трекера телом intake, повтор считается дублем."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from itertools import pairwise
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from planner.kernel import FROZEN
from planner.kernel.api import View
from planner.kernel.changes import Block, Put, Reply
from planner.kernel.messages import message
from planner.kernel.records import (
    ARRIVED,
    DEPARTED,
    FINISHED,
    INTERRUPTED,
    STARTED,
    Day,
    Engineer,
    Order,
    Plan,
    Point,
    PositionFact,
    StatusFact,
)

PLUGIN = "field-http"
PUSH = f"{PLUGIN}.push"
TRACKER = f"{PLUGIN}.tracker"
STATUSES = frozenset({DEPARTED, ARRIVED, STARTED, FINISHED, INTERRUPTED})
STAGES = (DEPARTED, ARRIVED, STARTED, FINISHED)
DEFAULT_ZONE = "Europe/Moscow"

Fact = PositionFact | StatusFact
OURS = ConfigDict(**FROZEN, allow_inf_nan=False)
FOREIGN = ConfigDict(frozen=True, allow_inf_nan=False)


class Settings(BaseModel):
    """Наибольшее число событий в одном пакете или теле трекера."""

    model_config = FROZEN

    max_batch: int = Field(default=1000, ge=1, le=10_000)


class PositionEvent(BaseModel):
    """Отметка положения телефона инженера (person) или машины (car) в секунду дня."""

    model_config = OURS

    type: Literal["position"]
    engineer_id: str
    at_s: int
    lat: float
    lon: float
    carrier: Literal["person", "car"] = "person"


class StatusEvent(BaseModel):
    """Статус визита в секунду дня."""

    model_config = FROZEN

    type: Literal["status"]
    engineer_id: str
    order_id: str
    status: str
    at_s: int


class TrackPoint(BaseModel):
    """Отметка трекера: время по часам (ISO 8601 или секунды эпохи) и координаты; лишние поля трекера не читаются."""

    model_config = FOREIGN

    time: str | float
    lat: float
    lon: float


class Track(BaseModel):
    """Тело трекера: устройство (id машины парка или инженера, число как строка) и его отметки."""

    model_config = FOREIGN

    device: str = Field(min_length=1, coerce_numbers_to_str=True)
    points: list[TrackPoint]


EVENT = TypeAdapter(Annotated[PositionEvent | StatusEvent, Field(discriminator="type")])


def push(args: Mapping[str, Any], view: View) -> Reply | Block:
    """Пакет телефона командой без плана: события по одному, неизвестное или сломанное отклоняет весь пакет."""
    if view.plan is not None:
        return Block(message(PLUGIN, "plan-bound"))
    settings = Settings.model_validate(view.settings)
    events = args.get("events")
    if not isinstance(events, list):
        return Block(message(PLUGIN, "bad-batch"))
    if len(events) > settings.max_batch:
        return Block(message(PLUGIN, "batch-too-large", max=settings.max_batch))
    found: list[Fact] = []
    for number, raw in enumerate(events, 1):
        try:
            event = EVENT.validate_python(raw)
        except ValidationError:
            return Block(message(PLUGIN, "bad-event", number=number))
        fact = _fact(event, view)
        if isinstance(fact, Block):
            return fact
        found.append(fact)
    normalized = _statuses(found, view)
    return normalized if isinstance(normalized, Block) else accepted(normalized, view)


def tracker(body: bytes, headers: Mapping[str, str], view: View) -> Reply | Block:
    """Тело трекера от инженера устройства: отметки дня каждому инженеру устройства, другого дня в счёт outside."""
    settings = Settings.model_validate(view.settings)
    try:
        track = Track.model_validate_json(body)
    except ValidationError:
        return Block(message(PLUGIN, "bad-batch"))
    if len(track.points) > settings.max_batch:
        return Block(message(PLUGIN, "batch-too-large", max=settings.max_batch))
    carriers = _carriers(track.device, view)
    if not carriers:
        return Block(message(PLUGIN, "unknown-device", device=track.device))
    if view.actor.subject not in {engineer_id for engineer_id, _ in carriers}:
        return Block(message(PLUGIN, "foreign-device", device=track.device))
    today = view.get(Day, view.day.day_id)
    zone_name = str(today.fields.get("timezone", DEFAULT_ZONE)) if today else DEFAULT_ZONE
    try:
        zone = ZoneInfo(zone_name)
    except (ZoneInfoNotFoundError, ValueError):
        return Block(message(PLUGIN, "bad-timezone", zone=zone_name))
    found: list[Fact] = []
    outside = 0
    for point in track.points:
        moment = local_time(point.time, zone)
        if moment is None:
            return Block(message(PLUGIN, "bad-time", value=point.time))
        if today is None or moment.date().isoformat() != today.date:
            outside += 1
            continue
        at_s = moment.hour * 3600 + moment.minute * 60 + moment.second
        found += [
            PositionFact(engineer_id, at_s, Point(point.lat, point.lon), carrier, TRACKER)
            for engineer_id, carrier in carriers
        ]
    reply = accepted(found, view)
    return replace(reply, result={**reply.result, "outside": outside})


def accepted(facts: Sequence[Fact], view: View) -> Reply:
    """Put новых фактов и итог "принято" и "повторы": повтор в пакете и уже записанный факт это дубль."""
    fresh: dict[tuple[type, str], Fact] = {}
    for fact in facts:
        if view.get(type(fact), fact.id) is None:
            fresh.setdefault((type(fact), fact.id), fact)
    return Reply(
        changes=tuple(Put(fact) for fact in fresh.values()),
        result={"accepted": len(fresh), "duplicates": len(facts) - len(fresh)},
    )


def local_time(value: str | float, zone: ZoneInfo) -> datetime | None:
    """Время трекера по часам зоны: ISO без пояса это время зоны, число это секунды эпохи; не прочитано: None."""
    try:
        moment = datetime.fromisoformat(value) if isinstance(value, str) else datetime.fromtimestamp(value, zone)
        return moment.replace(tzinfo=zone) if moment.tzinfo is None else moment.astimezone(zone)
    except (ValueError, OverflowError, OSError):
        return None


def _fact(event: PositionEvent | StatusEvent, view: View) -> Fact | Block:
    if view.get(Engineer, event.engineer_id) is None:
        return Block(message(PLUGIN, "unknown-engineer", engineer=event.engineer_id))
    if isinstance(event, PositionEvent):
        return PositionFact(event.engineer_id, event.at_s, Point(event.lat, event.lon), event.carrier, PUSH)
    if view.get(Order, event.order_id) is None:
        return Block(message(PLUGIN, "unknown-order", order=event.order_id))
    if event.status not in STATUSES:
        return Block(message(PLUGIN, "bad-status", status=event.status))
    assigned = any(
        event.order_id in plan.routes.get(event.engineer_id, ())
        for plan in view.all(Plan)
        if plan.status == "selected"
    )
    if not assigned:
        return Block(message(PLUGIN, "not-assigned", engineer=event.engineer_id, order=event.order_id))
    return StatusFact(event.engineer_id, event.order_id, event.status, event.at_s, PUSH)


def _statuses(facts: Sequence[Fact], view: View) -> list[Fact] | Block:
    grouped: dict[tuple[str, str], list[StatusFact]] = {
        (fact.engineer_id, fact.order_id): [] for fact in facts if isinstance(fact, StatusFact)
    }
    for fact in (*view.all(StatusFact), *facts):
        if isinstance(fact, StatusFact) and (fact.engineer_id, fact.order_id) in grouped:
            grouped[(fact.engineer_id, fact.order_id)].append(fact)
    canonical: dict[str, StatusFact] = {}
    for (engineer_id, order_id), statuses in grouped.items():
        for attempt in _attempts(statuses):
            terminals = [fact for fact in attempt if fact.status in (FINISHED, INTERRUPTED)]
            if terminals:
                terminal = next((fact for fact in terminals if view.get(StatusFact, fact.id)), terminals[0])
                for fact in attempt:
                    if fact.status == terminal.status:
                        canonical[fact.id] = terminal
                    elif fact.status in (FINISHED, INTERRUPTED) or fact.at_s > terminal.at_s:
                        return Block(message(PLUGIN, "visit-closed", engineer=engineer_id, order=order_id))
            ordered = sorted(
                (canonical.get(fact.id, fact) for fact in attempt if fact.status in STAGES),
                key=lambda fact: STAGES.index(fact.status),
            )
            if any(before.at_s > after.at_s for before, after in pairwise(ordered)):
                return Block(message(PLUGIN, "stage-order", engineer=engineer_id, order=order_id))
    return [canonical.get(fact.id, fact) if isinstance(fact, StatusFact) else fact for fact in facts]


def _attempts(statuses: Sequence[StatusFact]) -> list[list[StatusFact]]:
    attempts: list[list[StatusFact]] = [[]]
    terminal = None
    for fact in sorted(statuses, key=lambda fact: fact.at_s):
        if terminal and terminal.status == INTERRUPTED and fact.status == DEPARTED and fact.at_s > terminal.at_s:
            attempts.append([])
            terminal = None
        attempts[-1].append(fact)
        if terminal is None and fact.status in (FINISHED, INTERRUPTED):
            terminal = fact
    return attempts


def _carriers(device: str, view: View) -> list[tuple[str, str]]:
    """Инженеры устройства: трекер машины парка отмечает её экипаж как car, телефон инженера как person."""
    crew = [(engineer.id, "car") for engineer in view.all(Engineer) if engineer.vehicle_id == device]
    if crew:
        return crew
    return [(device, "person")] if view.get(Engineer, device) else []
