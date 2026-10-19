"""Плагин manual-edit: диспетчер переносит, снимает и закрепляет заявки, каждую правку проверяет валидатор."""

from __future__ import annotations

from collections.abc import Iterator

from planner.kernel.api import Nodes, PluginApi, Query, View, query_spec
from planner.kernel.evaluation import Evaluation, Explanation
from planner.kernel.manifest import Manifest
from planner.kernel.messages import message
from planner.kernel.records import RecordType
from planner.kernel.terms import DropPrice
from planner.plugins.manual_edit.candidates import Candidate, CandidatesArgs, candidates
from planner.plugins.manual_edit.edits import ID, Pin, Settings, move, pin, unassign, unpin

MANIFEST = Manifest(
    id=ID,
    version="1.0.0",
    contract="1.1",
    uses=("drop-price",),
    settings=Settings.model_json_schema(),
    i18n=ID,
    queries={"candidates": query_spec(CandidatesArgs, list[Candidate])},
)


def register(api: PluginApi) -> None:
    """Записи закреплений, команды правок, кандидаты переноса, цена закрепления и строки карточки заявки."""
    api.add("records", RecordType(f"{ID}.pin", Pin))
    api.add("commands", move, "move")
    api.add("commands", unassign, "unassign")
    api.add("commands", pin, "pin")
    api.add("commands", unpin, "unpin")
    api.add("queries", Query(candidates, CandidatesArgs, list[Candidate]), "candidates")
    api.add("objective", pinned_price)
    api.add("explanations", explain)


def pinned_price(view: View, nodes: Nodes) -> Iterator[DropPrice]:
    """Цена непостановки закреплённой заявки в своём ярусе, выше всех остальных по порядку ярусов деплойера."""
    tier = Settings.model_validate(view.settings).tier
    return (DropPrice(item.id, tier, 1) for item in view.all(Pin) if item.id in nodes.order_node)


def explain(evaluation: Evaluation, view: View) -> Iterator[Explanation]:
    """Строка непоставленной заявки, которую диспетчер закрепил или снял вручную в этом плане."""
    removed = Settings.model_validate(view.settings).removed
    for order_id in evaluation.unassigned:
        if view.get(Pin, order_id):
            yield Explanation(message(ID, "pin.not-placed"), order_id=order_id, topic=ID)
        elif view.plan and removed.get(order_id) == view.plan.id:
            yield Explanation(message(ID, "removed"), order_id=order_id, topic=ID)
