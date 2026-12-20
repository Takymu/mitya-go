"""Тела запросов и ответов HTTP API."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field, TypeAdapter

from planner.core import solver
from planner.core.metrics import MetricRow
from planner.core.models import Diff, Event, HHMM, Metrics, NewOrderEvent, Plan, PlanParams, Scenario, UrgentOrderEvent
from planner.kernel.vocabulary import MAX_ENGINEERS

ClockTime = Annotated[str, Field(pattern=r"^(([01]?\d|2[0-3]):[0-5]\d|24:00)$")]
_CLOCK_TIME = TypeAdapter(ClockTime)


def _event_clocks(event: Event) -> Event:
    _CLOCK_TIME.validate_python(event.time)
    if isinstance(event, (NewOrderEvent, UrgentOrderEvent)):
        _CLOCK_TIME.validate_python(event.order.window_start)
        _CLOCK_TIME.validate_python(event.order.window_end)
    return event


EventRequest = Annotated[Event, AfterValidator(_event_clocks)]

VARIANT_KEYS = (*solver.AUTO_OBJECTIVES, "balanced")
VARIANT_TITLES = {
    "min_engineers": "Меньше инженеров",
    "min_distance": "Меньший пробег",
    "balanced": "Ровная загрузка",
    "rating_priority": "Приоритет рейтинга · расширяемый резерв",
}


class ScenarioBrief(BaseModel):
    id: str
    name: str
    date: str
    orders: int
    engineers: int
    engineers_min: int
    events: int
    office: str


class PlanRequest(BaseModel):
    scenario_id: str
    params: PlanParams = Field(default_factory=PlanParams)
    engineer_count: int | None = Field(default=None, ge=1, le=MAX_ENGINEERS)
    resume_plan_id: str | None = None
    at_time: ClockTime | None = None


class LegsRequest(BaseModel):
    plan_id: str | None = None
    scenario_id: str | None = None
    engineer_count: int | None = Field(default=None, ge=1, le=MAX_ENGINEERS)
    routes: dict[str, list[str]]


class ControlReferenceOut(BaseModel):
    """Справочное сопоставление с фактическим ручным распределением."""

    available: bool
    summary: str = ""
    brigades: int = 0
    covered_orders: int = 0
    late_starts: int = 0
    rows: list[dict] = Field(default_factory=list)


class VariantOut(BaseModel):
    key: Literal["min_engineers", "min_distance", "balanced", "rating_priority"]
    title: str
    name: str | None = None
    plan_id: str
    metrics: Metrics


class PlanResponse(BaseModel):
    optimized: Plan
    baseline: Plan
    comparison: list[MetricRow]
    control: ControlReferenceOut
    scenario: Scenario
    variants: list[VariantOut] = Field(default_factory=list)
    diff: Diff | None = None
    undo_plan_id: str | None = None
    execution_time: HHMM | None = None


class SelectRequest(BaseModel):
    reset_execution: bool = False
    from_plan_id: str | None = None
    undo: bool = False
    operation_id: str | None = Field(default=None, max_length=120)
    at_time: ClockTime | None = None


class SaveRequest(BaseModel):
    plan_id: str
    name: str = Field(min_length=1, max_length=80)


class RenameSavedRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class ReplanResponse(BaseModel):
    plan: Plan
    diff: Diff
    scenario: Scenario
    variants: list[VariantOut] = Field(default_factory=list)


class ManualRequest(BaseModel):
    order_id: str
    engineer_id: str | None = None
    position: int | Literal["best"] = "best"
    expected_plan_id: str | None = None
    operation_id: str | None = Field(default=None, max_length=120)
    at_time: ClockTime | None = None
