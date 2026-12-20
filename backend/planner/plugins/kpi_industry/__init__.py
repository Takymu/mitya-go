"""Плагин kpi-industry: отраслевые показатели сервиса по оценке валидатора для сводки и сравнения планов."""

from __future__ import annotations

import math
from collections.abc import Collection, Iterator, Mapping, Sequence
from typing import Literal

from pydantic import BaseModel, Field

from planner.kernel import FROZEN
from planner.kernel.api import PluginApi, View
from planner.kernel.evaluation import Evaluation, Metric
from planner.kernel.manifest import Manifest
from planner.kernel.messages import Param, message
from planner.kernel.records import ORDER_ADDED, STARTED, Engineer, Event, Order, Route, StatusFact, Visit, is_emergency
from planner.kernel.vocabulary import DAY_MIN

ID = "kpi-industry"
MINUTE = {"type": "integer"}


class Settings(BaseModel):
    """Норма начала работ по аварии от сообщения о ней и запас до конца окна клиента, в минутах."""

    model_config = FROZEN

    emergency_norm_min: int = Field(default=120, ge=0, le=DAY_MIN)
    margin_min: int = Field(default=15, ge=0, le=DAY_MIN)


MANIFEST = Manifest(
    id=ID,
    version="1.0.0",
    contract="1.1",
    settings=Settings.model_json_schema(),
    fields={
        "order": {"priority": {"type": "string"}, "priority_tier": {"type": "integer"}, "window_end": MINUTE, "reported_at": MINUTE},
        "engineer": {"shift_start": MINUTE, "shift_end": MINUTE},
    },
    i18n=ID,
)


def register(api: PluginApi) -> None:
    """Показатели плана для сводки и сравнения."""
    api.add("metrics", industry)


def industry(evaluation: Evaluation, view: View) -> Iterator[Metric]:
    """Строки сравнения прототипа 14 из времён валидатора; строка без знаменателя не выводится."""
    settings = Settings.model_validate(view.settings)
    routes = [route for route in evaluation.routes.values() if route.visits]
    visits = [visit for route in routes for visit in route.visits]
    guessed = _guessed_starts(routes, view)
    yield from _emergencies(visits, guessed, evaluation.unassigned, settings.emergency_norm_min, view)
    if visits:
        yield from _service(routes, visits, guessed, settings.margin_min, view)


def _guessed_starts(routes: Sequence[Route], view: View) -> set[Visit]:
    """Замороженные визиты, у которых начало работ это минута другого факта с поля, а не started и не план."""
    facts = [fact for fact in view.all(StatusFact) if fact.at_s <= view.day.at_s]
    stamped = {(fact.engineer_id, fact.order_id, fact.at_s // 60) for fact in facts if fact.status != STARTED}
    started = {(fact.engineer_id, fact.order_id, fact.at_s // 60) for fact in facts if fact.status == STARTED}
    return {
        visit
        for route in routes
        for visit in route.visits
        if visit.frozen and (route.engineer_id, visit.order_id, visit.start) in stamped - started
    }


def _emergencies(
    visits: Sequence[Visit], guessed: Collection[Visit], unassigned: Sequence[str], norm: int, view: View
) -> Iterator[Metric]:
    started: dict[str, float] = {}
    for visit in visits:
        start = math.inf if visit in guessed else visit.start
        started[visit.order_id] = min(start, started.get(visit.order_id, start))
    added = {event.data.get("order_id"): event.at for event in view.all(Event) if event.kind == ORDER_ADDED}
    orders = (view.get(Order, order_id) for order_id in (*started, *unassigned))
    urgent = (order for order in orders if order is not None and is_emergency(order))
    reported = {order.id: _reported(order, added) for order in urgent}
    measured = {order_id: at for order_id, at in reported.items() if at is not None}
    if measured:
        in_norm = sum(order_id in started and started[order_id] - at <= norm for order_id, at in measured.items())
        yield _metric("emergencies-in-norm", in_norm, "higher", "count", norm=norm)


def _reported(order: Order, added: Mapping[str, int]) -> int | None:
    at = order.fields.get("reported_at")
    return at if at is not None else added.get(order.id)


def _service(
    routes: Sequence[Route], visits: Sequence[Visit], guessed: Collection[Visit], margin: int, view: View
) -> Iterator[Metric]:
    with_margin = sum(visit not in guessed and _has_margin(visit, margin, view) for visit in visits)
    yield _metric("visits-with-margin", with_margin, "higher", "count", margin=margin)
    placed = len({visit.order_id for visit in visits})
    yield _metric("orders-per-engineer", placed / len(routes), "higher", "")
    yield from _loads(routes, view)
    on_route = sum(route.travel_min + route.work_min + route.wait_min for route in routes)
    if on_route:
        yield _metric("travel-share", sum(route.travel_min for route in routes) / on_route, "lower", "share")
    waits = sorted(_wait(visit, route) for route in routes for visit in route.visits)
    yield _metric("wait-median", waits[len(waits) // 2], "lower", "min")
    yield _metric("wait-total", sum(route.wait_min for route in routes), "lower", "min")


def _has_margin(visit: Visit, margin: int, view: View) -> bool:
    order = view.get(Order, visit.order_id)
    end = order.fields.get("window_end") if order else None
    return end is None or end - visit.start >= margin


def _loads(routes: Sequence[Route], view: View) -> Iterator[Metric]:
    shifts = ((route, _shift_min(view.get(Engineer, route.engineer_id))) for route in routes)
    loads = [(route.work_min + route.travel_min) / shift for route, shift in shifts if shift > 0]
    if loads:
        least, most = min(loads), max(loads)
        yield _metric("load-least", least, None, "share")
        yield _metric("load-most", most, None, "share")
        yield _metric("load-spread", most - least, "lower", "share")


def _shift_min(engineer: Engineer | None) -> int:
    fields = engineer.fields if engineer else {}
    start, end = fields.get("shift_start"), fields.get("shift_end")
    return end - start if start is not None and end is not None else 0


def _wait(visit: Visit, route: Route) -> int:
    pause, resume = route.break_span or (0, 0)
    rest = max(0, min(resume, visit.start) - max(pause, visit.arrive))
    return visit.start - visit.arrive - rest


def _metric(
    path: str, value: float, better: Literal["higher", "lower"] | None, unit: str, /, **params: Param
) -> Metric:
    return Metric(f"{ID}.{path}", value, message(ID, path, **params), better, unit)
