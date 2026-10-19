"""Выбор исполнителя аварии: кто раньше всех начнёт работу, выехавшего срывают с пути в текущей точке."""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence
from dataclasses import dataclass, replace

from planner.kernel.api import Line, Moment, View
from planner.kernel.changes import Change, Put
from planner.kernel.evaluation import Evaluation
from planner.kernel.records import (
    DEPARTED,
    INTERRUPTED,
    ORDER_ADDED,
    Engineer,
    EngineerState,
    Event,
    Order,
    Point,
    PositionFact,
    StatusFact,
    Vehicle,
    Visit,
)
from planner.plugins.emergency_dispatch.order import URGENT_ORDER, created

SOURCE = "emergency-dispatch"
EARTH_RADIUS_M = 6_371_000


@dataclass(frozen=True)
class Dispatch:
    """Исполнитель аварии: id это id аварийной заявки, released это заявка, с пути к которой он сорван."""

    id: str
    engineer_id: str
    at: int
    released: str | None = None


@dataclass(frozen=True)
class Detour:
    """Инженер-кандидат в минуту события: визиты, которые остаются за ним, и черновые факты его разворота."""

    kept: tuple[str, ...]
    changes: tuple[Change, ...] = ()
    released: str | None = None


def choose_executor(moment: Moment, view: View) -> Sequence[Change] | None:
    """after:event: авария достаётся кандидату с самым ранним допустимым началом по валидатору, затем ближнему."""
    event = moment.event
    order = emergency_of(event, view)
    if event is None or order is None:
        return None
    marked = (Put(reported(order, event)),)
    detours = {
        engineer_id: detour(view, state, event.at)
        for engineer_id, state in view.day.engineers.items()
        if not state.closed
    }
    routes = {engineer_id: (*item.kept, order.id) for engineer_id, item in detours.items()}
    drafted = (*marked, *(change for item in detours.values() for change in item.changes))
    chosen = earliest(view.evaluate(routes, drafted), routes, order.id)
    if chosen is None:
        return marked
    taken = detours[chosen]
    return (*marked, *taken.changes, Put(Dispatch(order.id, chosen, event.at, taken.released)))


def emergency_of(event: Event | None, view: View) -> Order | None:
    """Аварийная заявка события order-added или новая заявка из события urgent-order, иначе None."""
    if event is not None and event.kind == URGENT_ORDER:
        return created(event, view)
    if event is None or event.kind != ORDER_ADDED:
        return None
    order = view.get(Order, str(event.data.get("order_id")))
    return order if urgent(order) else None


def urgent(order: Order | None) -> bool:
    """Аварийная ли заявка по полю priority."""
    return order is not None and order.fields.get("priority") == "urgent"


def live(view: View, order_id: str) -> bool:
    """Авария, пришедшая событием в течение дня, по отметке reported_live."""
    order = view.get(Order, order_id)
    return urgent(order) and order.fields.get("reported_live") is True


def reported(order: Order, event: Event) -> Order:
    """Заявка с отметкой живой аварии и минутой, когда о ней узнали, если минуты ещё нет."""
    fields = {**order.fields, "reported_live": True, "reported_at": order.fields.get("reported_at") or event.at}
    return replace(order, fields=fields)


def detour(view: View, state: EngineerState, at: int) -> Detour:
    """Разворот выехавшего к обычному визиту: факт interrupted и точка на пути; авария позже минуты вида без него."""
    done = tuple(visit.order_id for visit in state.done)
    visit = state.done[-1] if state.done else None
    if (
        visit is None
        or at > view.day.at
        or not on_the_way(view, state.engineer_id, visit)
        or live(view, visit.order_id)
    ):
        return Detour(done)
    stop = StatusFact(state.engineer_id, visit.order_id, INTERRUPTED, view.day.at_s, SOURCE)
    marks = () if tracked(view, state.engineer_id, visit) else (Put(position(view, state, visit)),)
    return Detour(done[:-1], (Put(stop), *marks), visit.order_id)


def on_the_way(view: View, engineer_id: str, visit: Visit) -> bool:
    """В пути к визиту: по фактам последний статус departed, без фактов минута до планового начала работ."""
    facts = [
        fact
        for fact in view.all(StatusFact)
        if (fact.engineer_id, fact.order_id) == (engineer_id, visit.order_id) and fact.at_s <= view.day.at_s
    ]
    if facts:
        return max(facts, key=lambda fact: fact.at_s).status == DEPARTED
    return view.day.at < visit.start


def tracked(view: View, engineer_id: str, visit: Visit) -> bool:
    """Есть ли отметка положения инженера с отъезда к визиту до минуты события."""
    return any(
        fact.engineer_id == engineer_id and visit.depart * 60 <= fact.at_s <= view.day.at_s
        for fact in view.all(PositionFact)
    )


def position(view: View, state: EngineerState, visit: Visit) -> PositionFact:
    """Отметка в минуту события на пути к визиту по доле пути; свой carrier не занимает id отметки телефона."""
    engineer = view.get(Engineer, state.engineer_id)
    target = view.get(Order, visit.order_id).point
    origin = departure(view, state, engineer) or target
    mode = mode_of(view, engineer)
    line = view.path(mode, (origin, target))[0]
    share = travelled(state, visit, view.day.at, visit.travel_min or leg_min(view, mode, origin, target, visit))
    lat, lon = along(((origin.lat, origin.lon), *line, (target.lat, target.lon)), share)
    return PositionFact(state.engineer_id, view.day.at_s, Point(lat, lon), carrier=SOURCE, source=SOURCE)


def departure(view: View, state: EngineerState, engineer: Engineer) -> Point | None:
    """Откуда инженер выехал к визиту: отметка после прошлой работы, точка прошлой заявки или старт дня."""
    previous = state.done[-2] if len(state.done) > 1 else None
    since, until = (previous.finish * 60 if previous else -1), state.done[-1].depart * 60
    marks = [fact for fact in view.all(PositionFact) if fact.engineer_id == engineer.id and since < fact.at_s <= until]
    if marks:
        return max(marks, key=lambda fact: fact.at_s).point
    if previous is not None:
        return view.get(Order, previous.order_id).point
    start = view.start_point(engineer)
    return start.point if start else None


def mode_of(view: View, engineer: Engineer) -> str:
    """Вид транспорта инженера: машины, если она задана, иначе его собственный."""
    vehicle = view.get(Vehicle, engineer.vehicle_id) if engineer.vehicle_id else None
    return vehicle.mode if vehicle else engineer.mode


def leg_min(view: View, mode: str, origin: Point, target: Point, visit: Visit) -> int:
    """Минуты переезда к визиту по матрице: у визита из одного факта departed своих минут пути нет."""
    matrix = view.travel(mode, (origin, target), (None, visit.order_id))
    return matrix.time_min[0][1] if matrix else 0


def travelled(state: EngineerState, visit: Visit, at: int, minutes: int) -> float:
    """Доля пути к визиту за minutes минут, пройденная к минуте at, без минут перерыва на этом отрезке."""
    if not minutes:
        return 1.0
    rest = state.break_span
    paused = max(0, min(at, rest[1]) - max(visit.depart, rest[0])) if rest else 0
    return min(1.0, max(0, at - visit.depart - paused) / minutes)


def along(line: Line, share: float) -> tuple[float, float]:
    """Точка на ломаной на доле share её длины по дуге большого круга."""
    lengths = [metres(a, b) for a, b in itertools.pairwise(line)]
    remaining = sum(lengths) * max(0.0, min(1.0, share))
    for (a, b), length in zip(itertools.pairwise(line), lengths, strict=True):
        if remaining <= length:
            part = remaining / length if length else 0.0
            return a[0] + (b[0] - a[0]) * part, a[1] + (b[1] - a[1]) * part
        remaining -= length
    return line[-1]


def metres(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Расстояние по дуге большого круга в метрах."""
    lat_a, lat_b = math.radians(a[0]), math.radians(b[0])
    half = math.sin((lat_b - lat_a) / 2) ** 2
    half += math.cos(lat_a) * math.cos(lat_b) * math.sin(math.radians(b[1] - a[1]) / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(half))


def earliest(evaluation: Evaluation, routes: dict[str, tuple[str, ...]], order_id: str) -> str | None:
    """Кандидат без нарушений с самым ранним началом аварии, затем с самым коротким переездом, затем по id."""
    blocked = {violation.engineer_id for violation in evaluation.violations}
    options = [
        (visit.start, visit.travel_m, engineer_id)
        for engineer_id in routes
        if engineer_id not in blocked and engineer_id in evaluation.routes
        for visit in evaluation.routes[engineer_id].visits
        if visit.order_id == order_id
    ]
    return min(options)[-1] if options else None
