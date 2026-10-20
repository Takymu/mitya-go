"""Выбор исполнителя аварии: кто раньше всех начнёт работу, выехавшего срывают с пути в текущей точке."""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence
from dataclasses import dataclass, replace

from planner.kernel import KERNEL
from planner.kernel.api import Line, Moment, View
from planner.kernel.changes import Change, Put
from planner.kernel.evaluation import Evaluation
from planner.kernel.messages import Message, message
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
from planner.plugins.emergency_dispatch.order import ID, URGENT_ORDER, created

SOURCE = "emergency-dispatch"
RANKS = {"excellent": 0, "good": 1, "lower": 2}
REFUSED = f"{KERNEL}.violation.allowed"
EARTH_RADIUS_M = 6_371_000


@dataclass(frozen=True)
class Dispatch:
    """Исполнитель аварии: id это id аварийной заявки, released это заявка, с пути к которой он сорван."""

    id: str
    engineer_id: str
    at: int
    released: str | None = None


@dataclass(frozen=True)
class Unserved:
    """Авария, которую некому взять: id это id аварийной заявки, reason это причина из пробной оценки."""

    id: str
    at: int
    reason: Message


@dataclass(frozen=True)
class Detour:
    """Инженер-кандидат в минуту события: визиты, которые остаются за ним, и черновые факты его разворота."""

    kept: tuple[str, ...]
    changes: tuple[Change, ...] = ()
    released: str | None = None


def choose_executor(moment: Moment, view: View) -> Sequence[Change] | None:
    """after:event: сначала в памяти раздаются аварии событий раньше этой без исполнителя, затем эта авария."""
    event = moment.event
    order = emergency_of(event, view)
    if event is None or order is None:
        return None
    settled: tuple[Change, ...] = ()
    for earlier, emergency in unsettled(view, event, order.id):
        settled = (*settled, *dispatched(view, earlier, emergency, settled))
    return dispatched(view, event, order, settled)


def dispatched(view: View, event: Event, order: Order, settled: tuple[Change, ...]) -> tuple[Change, ...]:
    """Авария кандидату с самым ранним допустимым началом за его ждущими авариями, затем ближнему; иначе отказ."""
    marked = (Put(reported(order, event)),)
    synthetic = set(view.query("synthetic-engineers", "ids", {}) or ())
    detours = {
        engineer_id: detour(view, state, event.at)
        for engineer_id, state in view.day.engineers.items()
        if not state.closed and engineer_id not in synthetic
    }
    queued = {engineer_id: [other.id for other in waiting(view, engineer_id, settled)] for engineer_id in detours}
    routes = {
        engineer_id: (*item.kept, *(other for other in queued[engineer_id] if other != order.id), order.id)
        for engineer_id, item in detours.items()
    }
    drafted = (*settled, *marked, *(change for item in detours.values() for change in item.changes))
    evaluation = view.evaluate(routes, drafted)
    chosen = earliest(evaluation, routes, order.id, view.query("rating", "tiers", {}) or {})
    if chosen is None:
        return (*marked, Put(Unserved(order.id, event.at, refusal(evaluation, routes, order.id))))
    taken = detours[chosen]
    return (*marked, *taken.changes, Put(Dispatch(order.id, chosen, event.at, taken.released)))


def unsettled(view: View, event: Event, order_id: str) -> tuple[tuple[Event, Order], ...]:
    """Живые аварии событий раньше event без исполнителя и отказа: after:event не видит записей соседей по запросу."""
    events = tuple(view.all(Event))
    ids = [item.id for item in events]
    known = {order_id, *(item.id for item in (*view.all(Dispatch), *view.all(Unserved)))}
    pending = alive(view)
    found: dict[str, tuple[Event, Order]] = {}
    for item in events[: ids.index(event.id)] if event.id in ids else ():
        order = emergency_of(item, view)
        if order is not None and order.id not in known and (order.id in pending or view.get(Order, order.id) is None):
            found.setdefault(order.id, (item, order))
    return tuple(found.values())


def announced(view: View) -> set[str]:
    """Аварийные заявки, о которых в дне есть событие: после нового запуска дня событий нет."""
    return {order.id for event in view.all(Event) if (order := emergency_of(event, view)) is not None}


def waiting(view: View, engineer_id: str, settled: Sequence[Change] = ()) -> tuple[Dispatch, ...]:
    """Ждущие аварии инженера по порядку назначения; чья авария, решает план-основа, без неё запись Dispatch."""
    known = announced(view) & alive(view)
    routes = view.plan.routes if view.plan else {}
    holder = {order_id: key for key, orders in routes.items() for order_id in orders}
    drafted = (change.record for change in settled if isinstance(change, Put) and isinstance(change.record, Dispatch))
    items = (*(item for item in view.all(Dispatch) if item.id in known), *drafted)
    return tuple(item for item in items if holder.get(item.id, item.engineer_id) == engineer_id)


def alive(view: View) -> set[str]:
    """Заявки pool, к которым ещё не выехали: отменённые и отложенные событиями из pool уже ушли."""
    return set(view.day.pool) - frozen(view)


def frozen(view: View) -> set[str]:
    """Заявки, к которым инженеры уже выехали (done)."""
    return {visit.order_id for state in view.day.engineers.values() for visit in state.done}


def refusal(evaluation: Evaluation, routes: dict[str, tuple[str, ...]], order_id: str) -> Message:
    """Нарушение кандидата, которому аварию можно отдать, сначала по ней самой; таких нет: no-engineer."""
    refused = {
        item.engineer_id for item in evaluation.violations if item.order_id == order_id and item.message.key == REFUSED
    }
    found = [item for item in evaluation.violations if item.engineer_id in routes and item.engineer_id not in refused]
    return min(found, key=lambda item: item.order_id != order_id).message if found else message(ID, "no-engineer")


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
    left = StatusFact(state.engineer_id, visit.order_id, DEPARTED, visit.depart * 60, SOURCE)
    started = (Put(left),) if not statuses(view, state.engineer_id, visit) else ()
    marks = () if tracked(view, state.engineer_id, visit) else trail(view, state, visit)
    return Detour(done[:-1], (*started, Put(stop), *marks), visit.order_id)


def statuses(view: View, engineer_id: str, visit: Visit) -> list[StatusFact]:
    """Факты статуса визита до минуты вида."""
    return [
        fact
        for fact in view.all(StatusFact)
        if (fact.engineer_id, fact.order_id) == (engineer_id, visit.order_id) and fact.at_s <= view.day.at_s
    ]


def on_the_way(view: View, engineer_id: str, visit: Visit) -> bool:
    """В пути к визиту: по фактам последний статус departed, без фактов минута до планового начала работ."""
    facts = statuses(view, engineer_id, visit)
    if facts:
        return max(facts, key=lambda fact: fact.at_s).status == DEPARTED
    return view.day.at < visit.start


def tracked(view: View, engineer_id: str, visit: Visit) -> bool:
    """Есть ли отметка положения инженера с отъезда к визиту до минуты события."""
    return any(
        fact.engineer_id == engineer_id and visit.depart * 60 <= fact.at_s <= view.day.at_s
        for fact in view.all(PositionFact)
    )


def trail(view: View, state: EngineerState, visit: Visit) -> tuple[Change, ...]:
    """Отметки в точке отъезда и в минуту события: фактический прерванный визит получает метры по прямой."""
    engineer = view.get(Engineer, state.engineer_id)
    target = view.get(Order, visit.order_id).point
    origin = departure(view, state, engineer) or target
    here = Put(position(view, state, visit, engineer, origin, target))
    if visit.depart * 60 >= view.day.at_s:
        return (here,)
    return (Put(PositionFact(state.engineer_id, visit.depart * 60, origin, carrier=SOURCE, source=SOURCE)), here)


def position(
    view: View, state: EngineerState, visit: Visit, engineer: Engineer, origin: Point, target: Point
) -> PositionFact:
    """Отметка в минуту события на пути к визиту по доле пути; свой carrier не занимает id отметки телефона."""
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


def earliest(
    evaluation: Evaluation, routes: dict[str, tuple[str, ...]], order_id: str, tiers: dict[str, str]
) -> str | None:
    """Кандидат без нарушений с самым ранним началом аварии, затем с лучшим ярусом рейтинга, переездом, по id."""
    blocked = {violation.engineer_id for violation in evaluation.violations}
    options = [
        (visit.start, RANKS.get(tiers.get(engineer_id, ""), len(RANKS)), visit.travel_m, engineer_id)
        for engineer_id in routes
        if engineer_id not in blocked and engineer_id in evaluation.routes
        for visit in evaluation.routes[engineer_id].visits
        if visit.order_id == order_id
    ]
    return min(options)[-1] if options else None
