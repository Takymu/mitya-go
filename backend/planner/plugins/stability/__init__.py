"""Плагин stability: цена передачи заявки другому инженеру при расчёте от плана-основы."""

from __future__ import annotations

from collections.abc import Iterator, Mapping

from pydantic import BaseModel, Field

from planner.kernel import FROZEN
from planner.kernel.api import Nodes, PluginApi, View
from planner.kernel.evaluation import Evaluation, Metric
from planner.kernel.manifest import Manifest
from planner.kernel.messages import message
from planner.kernel.records import ORDER_ADDED, Event, Order, is_emergency
from planner.kernel.terms import PairPrice

PLUGIN = "stability"
TIER = "km"


class Settings(BaseModel):
    """Цена передачи заявки в метрах пробега: обычная и тихая, когда расчёт вызван только новой обычной заявкой."""

    model_config = FROZEN

    price_m: int = Field(default=3000, ge=0, le=300_000)
    quiet_price_m: int = Field(default=30_000, ge=0, le=300_000)


MANIFEST = Manifest(
    id=PLUGIN,
    version="1.0.0",
    contract="1.0",
    uses=("pair-price",),
    settings=Settings.model_json_schema(),
    fields={"order": {"priority": {"type": "string"}, "priority_tier": {"type": "integer"}}},
    i18n=PLUGIN,
)


def register(api: PluginApi) -> None:
    """Вклады плагина."""
    api.add("objective", objective)
    api.add("metrics", metrics)


def objective(view: View, nodes: Nodes) -> Iterator[PairPrice]:
    """Пара заявки плана-основы с другим инженером стоит цену передачи; без основы и в расчёте с нуля цены нет."""
    if view.plan is None or view.kernel.from_scratch:
        return
    settings = Settings.model_validate(view.settings)
    amount = settings.quiet_price_m if quiet(view) else settings.price_m
    before = assigned(view.plan.routes)
    for order_id in sorted(nodes.order_node.keys() & before.keys()):
        for engineer_id in nodes.start_node:
            if engineer_id != before[order_id]:
                yield PairPrice(engineer_id, order_id, TIER, amount)


def metrics(evaluation: Evaluation, view: View) -> Iterator[Metric]:
    """Заявки плана-основы, которые план отдал другому инженеру; без основы показателя нет."""
    if view.plan is None:
        return
    before = assigned(view.plan.routes)
    after = {visit.order_id: engineer_id for engineer_id, route in evaluation.routes.items() for visit in route.visits}
    moved = sum(before.get(order_id, engineer_id) != engineer_id for order_id, engineer_id in after.items())
    yield Metric(f"{PLUGIN}.moved", moved, message(PLUGIN, "metric.moved"), "lower", "count")


def assigned(routes: Mapping[str, tuple[str, ...]]) -> dict[str, str]:
    """Инженер каждой заявки маршрутов плана."""
    return {order_id: engineer_id for engineer_id, ids in routes.items() for order_id in ids}


def quiet(view: View) -> bool:
    """Расчёт вызван только новыми не аварийными заявками: им хватает свободного времени, день не перестраивается."""
    return bool(view.events) and all(event.kind == ORDER_ADDED and ordinary(view, event) for event in view.events)


def ordinary(view: View, event: Event) -> bool:
    """Заявка события есть в записях и не аварийная."""
    order = view.get(Order, event.data.get("order_id", ""))
    return order is not None and not is_emergency(order)
