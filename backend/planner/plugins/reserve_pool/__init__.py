"""Плагин reserve-pool: синтетические инженеры по профилям штата добавляются раундами, пока заявкам не хватает людей."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Any

from pydantic import BaseModel, Field

from planner.kernel import FROZEN
from planner.kernel.api import (
    Attempt,
    Nodes,
    Outcome,
    PluginApi,
    Query,
    View,
    query_spec,
)
from planner.kernel.changes import Block
from planner.kernel.evaluation import Evaluation, Explanation, Metric
from planner.kernel.manifest import Manifest
from planner.kernel.messages import message
from planner.kernel.records import Engineer, RecordType
from planner.kernel.settings import DEPLOYER_ONLY
from planner.kernel.terms import FixedPrice, Objective
from planner.plugins.reserve_pool.pool import Clone, Run, grown, profiles_of, rounds_of

ID = "reserve-pool"
SYNTHETIC = "synthetic-engineers"
TECHNICAL_LIMIT = 1200


class Settings(BaseModel):
    """Предел инженеров (не выше технического), число раундов, наименьший бюджет раунда, ярус найма (только деплойер)."""

    model_config = FROZEN

    maximum_engineers: int = Field(default=TECHNICAL_LIMIT, ge=1, le=TECHNICAL_LIMIT)
    max_rounds: int = Field(default=3, ge=1)
    min_round_s: int = Field(default=2, ge=1)
    tier: str = Field(default="engineers", json_schema_extra=DEPLOYER_ONLY)


class NoArgs(BaseModel):
    """Запрос без аргументов."""

    model_config = FROZEN


MANIFEST = Manifest(
    id=ID,
    version="1.0.0",
    contract="1.1",
    provides=(SYNTHETIC,),
    requires=("engine",),
    optional=("rating",),
    settings=Settings.model_json_schema(),
    queries={"ids": query_spec(NoArgs, list[str])},
    i18n=ID,
)


def register(api: PluginApi) -> None:
    """Вклады плагина."""
    api.add("records", RecordType(f"{ID}.clone", Clone))
    api.add("records", RecordType(f"{ID}.run", Run))
    api.add("strategy", rounds)
    api.add("objective", hire_price)
    api.add("explanations", explain)
    api.add("metrics", measure)
    api.add("queries", Query(synthetic, NoArgs, list[str]), key="ids")


def synthetic(args: Mapping[str, Any], view: View) -> list[str]:
    """Id синтетических инженеров вида, вместе с черновыми из попытки раунда."""
    return sorted(clone.id for clone in view.all(Clone))


def rounds(attempt: Attempt, view: View) -> Outcome | Block | None:
    """Стратегия: сначала штат, затем блоки профилям без людей или без отличных при приоритете рейтинга."""
    settings = Settings.model_validate(view.settings)
    profiles = profiles_of(view)
    if not profiles:
        return None
    maximum = settings.maximum_engineers
    if view.supports is not None and view.supports.limits.routes is not None:
        maximum = min(maximum, view.supports.limits.routes)
    return rounds_of(attempt, view, profiles, maximum, settings.max_rounds, settings.min_round_s)


def hire_price(view: View, nodes: Nodes) -> Iterator[Objective]:
    """Найм дороже всего штата: без роста покрытия или рейтинга штат не уступает работу клону."""
    tier = Settings.model_validate(view.settings).tier
    synthetic_ids = {clone.id for clone in view.all(Clone)}
    price = len(set(nodes.start_node) - synthetic_ids) + 1
    yield from (FixedPrice(clone_id, tier, price) for clone_id in sorted(synthetic_ids) if clone_id in nodes.start_node)


def explain(evaluation: Evaluation, view: View) -> Iterator[Explanation]:
    """Строка плана о занятых синтетических инженерах и пределе, строка у маршрута каждого из них."""
    used = grown(evaluation, view)
    if used:
        yield Explanation(message(ID, "used", count=len(used)), topic="reserve")
    run = view.get(Run, view.day.day_id)
    if run is not None and run.limit_reached:
        limit = run.maximum or Settings.model_validate(view.settings).maximum_engineers
        yield Explanation(message(ID, "limit", limit=limit), topic="reserve")
    for clone in used:
        prototype = view.get(Engineer, clone.prototype)
        name = prototype.name if prototype else clone.prototype
        yield Explanation(message(ID, "clone", prototype=name), engineer_id=clone.id, topic="reserve")


def measure(evaluation: Evaluation, view: View) -> Iterator[Metric]:
    """Число занятых синтетических инженеров."""
    yield Metric(f"{ID}.engineers", len(grown(evaluation, view)), message(ID, "metric.engineers"), "lower", "count")
