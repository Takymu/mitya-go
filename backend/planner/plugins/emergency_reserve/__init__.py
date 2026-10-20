"""Плагин emergency-reserve: резерв под аварии целыми инженерами, потолком работ старших или под целевое время."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Literal

from pydantic import BaseModel, Field

from planner.kernel import FROZEN
from planner.kernel.api import Nodes, PluginApi, View
from planner.kernel.evaluation import Evaluation, Explanation, Metric
from planner.kernel.manifest import Manifest
from planner.kernel.messages import message
from planner.kernel.records import Order, is_emergency
from planner.kernel.terms import Allowed, Capacity, Constraint, Demand
from planner.kernel.vocabulary import DAY_MIN
from planner.plugins.emergency_reserve.reserve import (
    SYNTHETIC,
    Reserve,
    full,
    partial,
    target,
)

ID = "emergency-reserve"
WORK = ID


class Settings(BaseModel):
    """mode: off, full (count целых), partial (count старших с потолком), target (по цели target_min для доли share)."""

    model_config = FROZEN

    mode: Literal["off", "full", "partial", "target"] = "off"
    count: int = Field(default=1, ge=0)
    load_cap_min: int = Field(default=360, ge=0, le=DAY_MIN)
    margin_min: int = Field(default=60, ge=0, le=DAY_MIN)
    target_min: int = Field(default=45, ge=1, le=DAY_MIN)
    share: float = Field(default=0.9, gt=0, le=1)
    per_day: float = Field(default=4.0, ge=0, le=DAY_MIN)
    skill: str = "emergency"


MANIFEST = Manifest(
    id=ID,
    version="1.0.0",
    contract="1.1",
    requires=("engine",),
    optional=(SYNTHETIC,),
    uses=("allowed", "capacity"),
    settings=Settings.model_json_schema(),
    fields={
        "order": {"priority": {"type": "string"}, "priority_tier": {"type": "integer"}},
        "engineer": {
            "skills": {"type": "array", "items": {"type": "string"}},
            "shift_start": {"type": "integer"},
            "shift_end": {"type": "integer"},
        },
    },
    i18n=ID,
)


def register(api: PluginApi) -> None:
    """Вклады плагина."""
    api.add("constraints", hold)
    api.add("explanations", explain)
    api.add("metrics", measure)


def chosen(view: View) -> Reserve:
    """Резерв по настройкам варианта."""
    settings = Settings.model_validate(view.settings)
    if settings.mode == "full":
        return full(view, settings.skill, settings.count)
    if settings.mode == "partial":
        return partial(view, settings.skill, settings.count, settings.load_cap_min, settings.margin_min)
    if settings.mode == "target":
        return target(view, settings.skill, settings.target_min, settings.share, settings.per_day)
    return Reserve()


def hold(view: View, nodes: Nodes) -> Iterator[Constraint]:
    """Обычные заявки не к целому резерву; у старших обычных работ не больше потолка; аварии открыты всем."""
    found = chosen(view)
    held = {candidate.engineer.id for candidate in found.held}
    regular = [order_id for order_id in nodes.order_node if not is_emergency(view.get(Order, order_id))]
    if held:
        others = frozenset(nodes.start_node) - held
        yield from (Allowed(order_id, others) for order_id in regular)
    if found.ceilings:
        yield from (Demand(order_id, WORK, view.duration(view.get(Order, order_id)) or 0) for order_id in regular)
        for engineer_id in nodes.start_node:
            ceiling = found.ceilings.get(engineer_id)
            yield Capacity(engineer_id, WORK, DAY_MIN if ceiling is None else max(0, ceiling - done(view, engineer_id)))


def done(view: View, engineer_id: str) -> int:
    """Минуты обычных работ инженера, уже сделанных к моменту расчёта."""
    state = view.day.engineers.get(engineer_id)
    visits = state.done if state else ()
    return sum(visit.finish - visit.start for visit in visits if not is_emergency(view.get(Order, visit.order_id)))


def explain(evaluation: Evaluation, view: View) -> Iterator[Explanation]:
    """Строки у резервных и старших и строка плана с итогом правила целевого времени."""
    settings = Settings.model_validate(view.settings)
    found = chosen(view)
    for candidate in found.held:
        yield Explanation(message(ID, "held"), engineer_id=candidate.engineer.id, topic="reserve")
    for engineer_id, ceiling in found.ceilings.items():
        yield Explanation(message(ID, "partial", cap=ceiling), engineer_id=engineer_id, topic="reserve")
    if found.best is not None:
        best = _percent(found.best)
        yield Explanation(message(ID, "unreachable", target=settings.target_min, best=best), topic="reserve")
    if found.share is not None:
        params = {"count": len(found.held), "target": settings.target_min, "share": _percent(found.share)}
        yield Explanation(message(ID, "target", margin=found.margin_min, **params), topic="reserve")
    if found.margin_min and not found.ceilings:
        yield Explanation(message(ID, "margin-missing", margin=found.margin_min), topic="reserve")


def measure(evaluation: Evaluation, view: View) -> Iterator[Metric]:
    """Число целых резервных и наибольшее время от ближайшего из них до утренней заявки."""
    found = chosen(view)
    if not found.held:
        return
    yield Metric(f"{ID}.count", len(found.held), message(ID, "metric.count"), None, "count")
    reach = max(map(min, zip(*(candidate.minutes for candidate in found.held))), default=0)
    yield Metric(f"{ID}.reach-max", reach, message(ID, "metric.reach-max"), "lower", "min")


def _percent(share: float) -> int:
    return round(100 * share)
