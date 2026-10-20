"""Плагин emergency-dispatch: авария из текущей точки инженера с закреплённым первым визитом."""

from __future__ import annotations

from collections.abc import Iterator, Mapping

from planner.kernel.api import Nodes, PluginApi, View
from planner.kernel.evaluation import Evaluation, Explanation
from planner.kernel.manifest import Manifest
from planner.kernel.messages import Message, message
from planner.kernel.records import Engineer, RecordType, Visit
from planner.kernel.terms import Allowed, FirstVisit
from planner.plugins.emergency_dispatch.dispatch import (
    Dispatch,
    Unserved,
    announced,
    choose_executor,
    waiting,
)
from planner.plugins.emergency_dispatch.order import ID, check_event

TOPIC = "emergency"
TEXT = {"type": "string"}
WHOLE = {"type": "integer"}

MANIFEST = Manifest(
    id=ID,
    version="1.0.0",
    contract="1.1",
    provides=(ID,),
    requires=("start-point", "engine"),
    optional=("rating", "synthetic-engineers"),
    uses=("first-visit", "allowed"),
    fields={
        "order": {
            **{name: TEXT for name in ("address", "district", "skill", "work_type", "hd_type", "priority", "event_id")},
            **{name: WHOLE for name in ("duration_min", "window_start", "window_end", "reported_at", "priority_tier")},
            "geocode_quality": TEXT,
            "reported_live": {"type": "boolean"},
        }
    },
    i18n=ID,
)


def register(api: PluginApi) -> None:
    """Вклады плагина."""
    api.add("records", RecordType(f"{ID}.dispatch", Dispatch))
    api.add("records", RecordType(f"{ID}.unserved", Unserved))
    api.on("before:event", check_event)
    api.on("after:event", choose_executor)
    api.add("constraints", first_visit)
    api.add("constraints", assignments)
    api.add("initial", seed)
    api.add("explanations", explain)


def queues(view: View, nodes: Nodes) -> dict[str, tuple[str, ...]]:
    """Ждущие аварии инженеров, у которых есть авария не из плана-основы; новая не обгоняет прежние."""
    planned = {order_id for orders in (view.plan.routes.values() if view.plan else ()) for order_id in orders}
    engineers = sorted({item.engineer_id for item in view.all(Dispatch) if item.id not in planned})
    found = {key: tuple(item.id for item in waiting(view, key) if item.id in nodes.order_node) for key in engineers}
    return {key: orders for key, orders in found.items() if set(orders) - planned}


def first_visit(view: View, nodes: Nodes) -> Iterator[FirstVisit]:
    """Самая ранняя ждущая авария это первый незамороженный визит своего исполнителя."""
    return (FirstVisit(engineer_id, orders[0]) for engineer_id, orders in queues(view, nodes).items())


def assignments(view: View, nodes: Nodes) -> Iterator[Allowed]:
    """Ждущие аварии нового назначения остаются у выбранного исполнителя."""
    return (
        Allowed(order_id, frozenset((engineer_id,)))
        for engineer_id, orders in queues(view, nodes).items()
        for order_id in orders
    )


def seed(view: View, nodes: Nodes) -> Mapping[str, tuple[str, ...]] | None:
    """Стартовое решение: план-основа, у исполнителя его ждущие аварии по очереди впереди остальных визитов."""
    chosen = queues(view, nodes)
    if not chosen or view.plan is None or view.kernel.from_scratch:
        return None
    taken = {order_id for orders in chosen.values() for order_id in orders}
    kept = {engineer_id: tuple(o for o in orders if o not in taken) for engineer_id, orders in view.plan.routes.items()}
    return {**kept, **{engineer_id: (*orders, *kept.get(engineer_id, ())) for engineer_id, orders in chosen.items()}}


def explain(evaluation: Evaluation, view: View) -> Iterator[Explanation]:
    """Почему авария у этого инженера, за какой аварией она ждёт и откуда он едет; почему аварию некому взять."""
    known = announced(view)
    placed = {visit.order_id for route in evaluation.routes.values() for visit in route.visits}
    for lost in view.all(Unserved):
        if lost.id in known and lost.id not in placed:
            yield Explanation(message(ID, "nobody"), order_id=lost.id, topic=TOPIC)
            yield Explanation(lost.reason, order_id=lost.id, topic=TOPIC)
    emergencies = {other.id for other in view.all(Dispatch) if other.id in known}
    for item in view.all(Dispatch):
        route = evaluation.routes.get(item.engineer_id)
        ahead = [visit.order_id for visit in route.visits if not visit.frozen] if route else []
        if item.id not in known or item.id not in ahead:
            continue
        before = [order_id for order_id in ahead[: ahead.index(item.id)] if order_id in emergencies]
        if before:
            queued = message(ID, "queued", order=before[-1])
            yield Explanation(queued, order_id=item.id, engineer_id=item.engineer_id, topic=TOPIC)
        line = executor(view, item, route.visits)
        yield Explanation(line, order_id=item.id, engineer_id=item.engineer_id, topic=TOPIC)
        if ahead[0] != item.id:
            continue
        yield Explanation(message(ID, "chosen"), order_id=item.id, engineer_id=item.engineer_id, topic=TOPIC)
        if item.released:
            found = message(ID, "from-current-point", order=item.released)
            yield Explanation(found, order_id=item.id, engineer_id=item.engineer_id, topic=TOPIC)


def executor(view: View, item: Dispatch, visits: tuple[Visit, ...]) -> Message:
    """Исполнитель, его состояние в минуту события по начатым визитам оценки, прибытие и начало аварийного визита."""
    engineer = view.get(Engineer, item.engineer_id)
    visit = next(visit for visit in visits if visit.order_id == item.id)
    busy = next((v for v in visits if v.frozen and v.depart <= item.at < v.finish), None)
    if item.released:
        state, order = "on-the-way", item.released
    elif busy is None:
        state, order = "free", None
    else:
        state, order = ("on-the-way" if item.at < busy.arrive else "at-work"), busy.order_id
    where = {"order": order} if order else {}
    name = engineer.name if engineer else item.engineer_id
    return message(
        ID, "executor", engineer=name, at=item.at, state=state, start=visit.start, arrive=visit.arrive, **where
    )
