"""Симулятор поля в базе: факты окна по выбранному плану и ответ клиента; день считается раз на версию плана."""

from __future__ import annotations

import threading
from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from planner.kernel.api import View
from planner.kernel.changes import Block, Change, Delete, Put
from planner.kernel.evaluation import Evaluation, Explanation
from planner.kernel.messages import Message, message
from planner.kernel.records import (
    INTERRUPTED,
    Engineer,
    Order,
    Point,
    Route,
    StatusFact,
    Vehicle,
)
from planner.plugins.field_sim.simulator import (
    ACCEPTED,
    FORGOT_VISIT,
    NOT_HOME,
    PLUGIN,
    Coords,
    Crew,
    Fact,
    Leg,
    Phase,
    Settings,
    Simulated,
    Times,
    simulate,
    window,
)

CAR = "car"
PUBLIC = "public"
SELECTED = "selected"
KEPT_DAYS = 8
LINK = "engineer-link"
SWITCH = "day"


@dataclass(frozen=True)
class Switch:
    """Диспетчер включил или выключил имитацию GPS в дне; запись важнее настройки enabled."""

    id: str
    enabled: bool
    revision: int = 0


@dataclass(frozen=True)
class NotHome:
    """Заявка дня, у которой ответ клиента насильно "нет дома", для съёмки и проверок; id это id заявки."""

    id: str


def connect(args: Mapping[str, Any], view: View) -> list[Put]:
    """Включает имитацию GPS в дне для инженеров без выданной ссылки."""
    previous = view.get(Switch, SWITCH)
    return [Put(Switch(SWITCH, True, previous.revision + 1 if previous else 1))]


def disconnect(args: Mapping[str, Any], view: View) -> list[Put]:
    """Выключает имитацию GPS в дне."""
    previous = view.get(Switch, SWITCH)
    return [Put(Switch(SWITCH, False, previous.revision if previous else 0))]


def not_home(args: Mapping[str, Any], view: View) -> Sequence[Change] | Block:
    """Заставляет визит закончиться отказом клиента; off снимает запись, без неё ничего не меняет."""
    order_id = str(args.get("order_id", ""))
    if view.get(Order, order_id) is None:
        return Block(message(PLUGIN, "not-home.unknown", order=order_id))
    if args.get("off") is True:
        return [Delete(NotHome, order_id)] if view.get(NotHome, order_id) else []
    return [Put(NotHome(order_id))]


def driven(args: Mapping[str, Any], view: View) -> list[str]:
    """Инженеры выбранного плана, которых сейчас ведёт имитация; выключена: пусто."""
    if not settings_of(view).enabled or view.plan is None:
        return []
    skipped = linked(view)
    return sorted(engineer for engineer, orders in view.plan.routes.items() if orders and engineer not in skipped)


def enabled(args: Mapping[str, Any], view: View) -> bool:
    """Состояние переключателя имитации независимо от выданных инженерам ссылок."""
    return settings_of(view).enabled


def settings_of(view: View) -> Settings:
    """Настройки плагина с переключателем дня поверх enabled."""
    settings = Settings.model_validate(view.settings)
    switch = view.get(Switch, SWITCH)
    return settings.model_copy(update={"enabled": switch.enabled}) if switch else settings


def linked(view: View) -> frozenset[str]:
    """Инженеры с выданной ссылкой engineer-link: их факты шлёт только телефон."""
    found = view.query(LINK, "presence", {}) if view.provided(LINK) else None
    return frozenset(item["engineer_id"] for item in found or () if item["linked"])


@dataclass(frozen=True)
class FieldSim:
    """Источник simulator и объяснения: день симуляции хранится по дню, плану, версии и настройкам."""

    days: dict[tuple, Simulated] = field(default_factory=dict, compare=False, repr=False)
    lock: threading.Lock = field(default_factory=threading.Lock, compare=False, repr=False)

    def facts(self, since_s: int, until_s: int, view: View) -> Sequence[Fact]:
        """Факты окна [since_s, until_s) по выбранному плану; выключен или плана нет: ничего."""
        simulated = self.simulated(view, since_s)
        return window(simulated.facts, since_s, until_s) if simulated else ()

    def explain(self, evaluation: Evaluation, view: View) -> Iterator[Explanation]:
        """Строка об ответе клиента у каждого визита выбранного плана, который часы дня уже симулировали."""
        settings = settings_of(view)
        simulated = self.days.get(_key(view, settings)) if view.plan and view.plan.status == SELECTED else None
        for times in simulated.visits if simulated else ():
            text = answer_text(times, view.day.at_s, settings)
            yield Explanation(text, order_id=times.order_id, engineer_id=times.engineer_id, topic="customer")

    def simulated(self, view: View, now_s: int) -> Simulated | None:
        """День симуляции версии плана из памяти, иначе расчёт по её плановому расписанию и фактам дня в now_s."""
        settings = settings_of(view)
        key = _key(view, settings)
        if key is None:
            return None
        with self.lock:
            if key not in self.days:
                while len(self.days) >= KEPT_DAYS:
                    self.days.pop(next(iter(self.days)))
                schedule = view.evaluate(view.plan.routes, only=())
                skipped = linked(view)
                forced = forced_not_home(view)
                self.days[key] = simulate(
                    crews(view, schedule, settings.seed, skipped), settings, now_s, forced_not_home=forced
                )
            return self.days[key]


def _key(view: View, settings: Settings) -> tuple | None:
    """День, план, версия, настройки, переключатель, инженеры со ссылкой и принудительные отказы; выключен или плана нет: None."""
    plan = view.plan
    if not settings.enabled or plan is None:
        return None
    return (plan.day_id, plan.id, plan.version, settings, view.get(Switch, SWITCH), linked(view), forced_not_home(view))


def forced_not_home(view: View) -> frozenset[str]:
    """Заявки дня с записью NotHome: их визит симулятор заканчивает отказом клиента."""
    return frozenset(record.id for record in view.all(NotHome))


def answer_text(times: Times, now_s: int, settings: Settings) -> Message:
    """Ответ клиента в секунду now_s: подтвердил, ждём или почему нет (по приезде, а "нет дома" после прерывания)."""
    if times.outcome == ACCEPTED and times.accepted_at_s is not None and times.accepted_at_s <= now_s:
        return message(PLUGIN, "answer.accepted", at=times.accepted_at_s // 60)
    known_s = times.finish_s if times.outcome == NOT_HOME else times.arrival_s
    if times.outcome == ACCEPTED or known_s > now_s:
        return message(PLUGIN, "answer.waiting")
    if times.outcome == NOT_HOME:
        return message(PLUGIN, "answer.not-home", wait=settings.wait_min)
    if times.outcome == FORGOT_VISIT:
        return message(PLUGIN, "answer.forgot-visit", late=times.late_s // 60)
    return message(PLUGIN, "answer.forgot-button")


def crews(view: View, evaluation: Evaluation, seed: int, skipped: frozenset[str] = frozenset()) -> list[Crew]:
    """Инженеры плана без skipped со всеми визитами от старта дня; шаги, которые уже есть в дне, остаются на местах."""
    reached = _reached(view)
    found = []
    for route in evaluation.routes.values():
        if route.engineer_id in skipped:
            continue
        engineer = view.get(Engineer, route.engineer_id)
        legs = _legs(view, engineer, route, seed, reached) if engineer else ()
        if legs:
            found.append(Crew(route.engineer_id, legs, route.break_span, mode_of(view, engineer) == CAR))
    return found


def _reached(view: View) -> dict[tuple[str, str], dict[str, int]]:
    """Секунды шагов нынешней попытки визита по фактам дня; прерванная попытка не в счёт."""
    found: dict[tuple[str, str], dict[str, int]] = defaultdict(dict)
    for fact in sorted(view.all(StatusFact), key=lambda fact: fact.at_s):
        steps = found[fact.engineer_id, fact.order_id]
        if fact.status == INTERRUPTED:
            steps.clear()
        else:
            steps[fact.status] = fact.at_s
    return found


def _legs(
    view: View, engineer: Engineer, route: Route, seed: int, reached: dict[tuple[str, str], dict[str, int]]
) -> tuple[Leg, ...]:
    """Визиты с ломаной от точки выезда до адреса, местом машины от arrival:car и шагами из дня."""
    stops = [
        (visit, order.point) for visit in route.visits if (order := view.get(Order, visit.order_id)) and order.point
    ]
    start = view.start_point(engineer)
    origin = start.point if start else (stops[0][1] if stops else None)
    if origin is None:
        return ()
    mode = mode_of(view, engineer)
    points = (origin, *(point for _, point in stops))
    lines = tuple((_coords(begin), _coords(end)) for begin, end in zip(points, points[1:]))
    phases = _transit(view, points) if mode == PUBLIC else ((),) * len(stops)
    return tuple(
        Leg(
            visit,
            (_coords(begin), *line, _coords(point)),
            _park(view, mode, point, visit.arrive, seed),
            reached.get((engineer.id, visit.order_id), {}),
            phase,
        )
        for (visit, point), line, begin, phase in zip(stops, lines, points, phases)
    )


def _transit(view: View, points: Sequence[Point]) -> tuple[tuple[Phase, ...], ...]:
    """Участки поездки каждого отрезка из запроса trip по линиям графа: пешком, ожидание на остановке, поездка."""
    try:
        answer = view.query("travel-time", "trip", {"points": [_coords(point) for point in points], "shapes": False})
    except ValueError:
        answer = None
    trips = answer["trips"] if answer else [[] for _ in points[1:]]
    return tuple(tuple(phase for leg in legs for phase in _phases(leg)) for legs in trips)


def _phases(leg: Mapping[str, Any]) -> tuple[Phase, ...]:
    path = tuple(tuple(point) for point in leg["path"])
    if not path:
        return ()
    params = leg["text"]["params"]
    riding = (params["minutes"], path)
    return ((params["wait"], path[:1]), riding) if leg["mode"] != "walk" else (riding,)


def _park(view: View, mode: str, point: Point, at: int, seed: int) -> Coords | None:
    if mode != CAR:
        return None
    place = view.arrival(mode, point, at, seed).park
    return _coords(place) if place else None


def _coords(point: Point) -> Coords:
    return point.lat, point.lon


def mode_of(view: View, engineer: Engineer) -> str:
    """Вид транспорта инженера: машина парка, если задана, иначе свой."""
    vehicle = view.get(Vehicle, engineer.vehicle_id) if engineer.vehicle_id else None
    return vehicle.mode if vehicle else engineer.mode
