"""Плагин emergency-dispatch: авария из текущей точки инженера с закреплённым первым визитом."""

from __future__ import annotations

from collections.abc import Iterator, Mapping

from planner.kernel.api import Nodes, PluginApi, View
from planner.kernel.evaluation import Evaluation, Explanation
from planner.kernel.manifest import Manifest
from planner.kernel.messages import message
from planner.kernel.records import Event, RecordType
from planner.kernel.terms import FirstVisit
from planner.plugins.emergency_dispatch.dispatch import (
    Dispatch,
    choose_executor,
    emergency_of,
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
    uses=("first-visit",),
    fields={
        "order": {
            **{name: TEXT for name in ("address", "district", "skill", "work_type", "hd_type", "priority", "event_id")},
            **{name: WHOLE for name in ("duration_min", "window_start", "window_end", "reported_at")},
            "geocode_quality": TEXT,
            "reported_live": {"type": "boolean"},
        }
    },
    i18n=ID,
)


def register(api: PluginApi) -> None:
    """Вклады плагина."""
    api.add("records", RecordType(f"{ID}.dispatch", Dispatch))
    api.on("before:event", check_event)
    api.on("after:event", choose_executor)
    api.add("constraints", first_visit)
    api.add("initial", seed)
    api.add("explanations", explain)


def pinned(view: View, nodes: Nodes) -> tuple[Dispatch, ...]:
    """Аварии из событий дня, которых нет в плане-основе и которые ждут выезда исполнителя, по минуте и id."""
    planned = {order_id for orders in (view.plan.routes.values() if view.plan else ()) for order_id in orders}
    fresh = announced(view) - planned
    waiting = (item for item in view.all(Dispatch) if item.id in fresh and item.id in nodes.order_node)
    return tuple(sorted(waiting, key=lambda item: (item.at, item.id)))


def announced(view: View) -> set[str]:
    """Аварийные заявки, о которых в дне есть событие: после нового запуска дня событий нет."""
    return {order.id for event in view.all(Event) if (order := emergency_of(event, view)) is not None}


def first_visit(view: View, nodes: Nodes) -> Iterator[FirstVisit]:
    """Авария это первый незамороженный визит своего исполнителя; две у одного инженера база видит конфликтом."""
    return (FirstVisit(item.engineer_id, item.id) for item in pinned(view, nodes))


def seed(view: View, nodes: Nodes) -> Mapping[str, tuple[str, ...]] | None:
    """Стартовое решение: план-основа, у исполнителя его аварии впереди остальных визитов; без аварии None."""
    chosen: dict[str, tuple[str, ...]] = {}
    for item in pinned(view, nodes):
        chosen[item.engineer_id] = (*chosen.get(item.engineer_id, ()), item.id)
    if not chosen or view.plan is None or view.kernel.from_scratch:
        return None
    taken = {order_id for orders in chosen.values() for order_id in orders}
    kept = {engineer_id: tuple(o for o in orders if o not in taken) for engineer_id, orders in view.plan.routes.items()}
    return {**kept, **{engineer_id: (*orders, *kept.get(engineer_id, ())) for engineer_id, orders in chosen.items()}}


def explain(evaluation: Evaluation, view: View) -> Iterator[Explanation]:
    """Почему авария у этого инженера и откуда он едет, пока она его первый незамороженный визит и её событие в дне."""
    known = announced(view)
    for item in view.all(Dispatch):
        route = evaluation.routes.get(item.engineer_id)
        first = next((visit for visit in route.visits if not visit.frozen), None) if route else None
        if first is None or first.order_id != item.id or item.id not in known:
            continue
        yield Explanation(message(ID, "chosen"), order_id=item.id, engineer_id=item.engineer_id, topic=TOPIC)
        if item.released:
            found = message(ID, "from-current-point", order=item.released)
            yield Explanation(found, order_id=item.id, engineer_id=item.engineer_id, topic=TOPIC)
