"""Плагин manual-edit: диспетчер переносит, снимает и закрепляет заявки, каждую правку проверяет валидатор."""

from __future__ import annotations

from collections.abc import Iterator

from planner.kernel.api import Nodes, PluginApi, View
from planner.kernel.evaluation import Evaluation, Explanation
from planner.kernel.manifest import Manifest
from planner.kernel.messages import message
from planner.kernel.records import Order, Plan, RecordType, is_emergency
from planner.kernel.terms import Allowed, DropPrice
from planner.plugins.manual_edit.edits import ID, Pin, Settings, move, pin, unassign, unpin

MANIFEST = Manifest(
    id=ID,
    version="1.0.0",
    contract="1.1",
    uses=("drop-price", "allowed"),
    settings=Settings.model_json_schema(),
    fields={"order": {"priority": {"type": "string"}, "priority_tier": {"type": "integer"}}},
    i18n=ID,
)


def register(api: PluginApi) -> None:
    """Записи закреплений, команды правок, цена закрепления и строки карточки заявки."""
    api.add("records", RecordType(f"{ID}.pin", Pin))
    api.add("commands", move, "move")
    api.add("commands", unassign, "unassign")
    api.add("commands", pin, "pin")
    api.add("commands", unpin, "unpin")
    api.add("objective", pinned_price)
    api.add("constraints", removed_assignments)
    api.add("explanations", explain)


def pinned_price(view: View, nodes: Nodes) -> Iterator[DropPrice]:
    """Цена непостановки закреплённой заявки в своём ярусе, выше всех остальных по порядку ярусов деплойера."""
    tier = Settings.model_validate(view.settings).tier
    return (DropPrice(item.id, tier, 1) for item in view.all(Pin) if item.id in nodes.order_node)


def removed_assignments(view: View, nodes: Nodes) -> Iterator[Allowed]:
    settings = Settings.model_validate(view.settings)
    if settings.preserve_removed:
        for order_id in settings.removed.keys() & nodes.order_node.keys():
            yield Allowed(order_id, frozenset())


def explain(evaluation: Evaluation, view: View) -> Iterator[Explanation]:
    """Строка непоставленной заявки, которую диспетчер закрепил или снял вручную в этом плане."""
    settings = Settings.model_validate(view.settings)
    removed = settings.removed
    retained = settings.preserve_removed or view.plan and view.plan.origin == "recompute" and not view.kernel.from_scratch
    for order_id in evaluation.unassigned:
        if view.get(Pin, order_id):
            yield Explanation(message(ID, "pin.not-placed"), order_id=order_id, topic=ID)
            for emergency in _displacing(order_id, evaluation, view):
                yield Explanation(message(ID, "pin.emergency", order=emergency), order_id=order_id, topic=ID)
        elif view.plan and order_id in removed and (removed[order_id] == view.plan.id or retained):
            yield Explanation(message(ID, "removed"), order_id=order_id, topic=ID)


def _displacing(order_id: str, evaluation: Evaluation, view: View) -> Iterator[str]:
    """Аварии, которых не было в родительском плане, на маршрутах, где там стояла закреплённая заявка."""
    parent = view.get(Plan, view.plan.parent_id) if view.plan and view.plan.parent_id else None
    routes = parent.routes if parent else {}
    before = {item for ids in routes.values() for item in ids}
    holders = (evaluation.routes.get(engineer_id) for engineer_id, ids in routes.items() if order_id in ids)
    taken = dict.fromkeys(visit.order_id for route in holders if route for visit in route.visits)
    for item in taken:
        order = view.get(Order, item)
        if item not in before and is_emergency(order):
            yield item
