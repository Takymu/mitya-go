"""Плагин load-balance: цена разброса загрузки, работа расходится по инженерам ровнее."""

from __future__ import annotations

from collections.abc import Iterator

from pydantic import BaseModel, Field

from planner.kernel import FROZEN
from planner.kernel.api import Nodes, PluginApi, View
from planner.kernel.evaluation import Evaluation, Metric
from planner.kernel.manifest import Manifest
from planner.kernel.messages import message
from planner.kernel.terms import LoadSpread

PLUGIN = "load-balance"
TIER = "km"


class Settings(BaseModel):
    """Цена минуты разброса загрузки в метрах пробега."""

    model_config = FROZEN

    per_min: int = Field(default=300, ge=0, le=3000)


MANIFEST = Manifest(
    id=PLUGIN,
    version="1.0.0",
    contract="1.0",
    uses=("load-spread",),
    settings=Settings.model_json_schema(),
    i18n=PLUGIN,
)


def register(api: PluginApi) -> None:
    """Вклады плагина."""
    api.add("objective", objective)
    api.add("metrics", metrics)


def objective(view: View, nodes: Nodes) -> Iterator[LoadSpread]:
    """Разброс загрузки в ярусе км; начальную загрузку инженера даёт база."""
    yield LoadSpread(TIER, Settings.model_validate(view.settings).per_min)


def metrics(evaluation: Evaluation, view: View) -> Iterator[Metric]:
    """Разброс, за который платит цель: наибольшая итоговая загрузка минус наименьшая начальная, по новым визитам."""
    loads = []
    for engineer_id, route in evaluation.routes.items():
        added = [visit for visit in route.visits if not visit.frozen]
        state = view.day.engineers.get(engineer_id)
        initial = state.load_min if state else 0
        if added:
            loads.append((initial, initial + sum(visit.travel_min + visit.finish - visit.start for visit in added)))
    spread = max(final for _, final in loads) - min(initial for initial, _ in loads) if loads else 0
    yield Metric(f"{PLUGIN}.spread", spread, message(PLUGIN, "metric.spread"), "lower", "min")
