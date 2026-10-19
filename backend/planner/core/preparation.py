"""Один снимок данных для интерфейса, базы сравнения и оптимизации."""

from __future__ import annotations

from planner.core.duration import with_duration
from planner.core.home import prepare_starts
from planner.core.models import PlanParams, Scenario
from planner.core.personnel import prepare_ratings


def prepare(scenario: Scenario, params: PlanParams | None = None) -> Scenario:
    params = params or PlanParams()
    working = scenario.model_copy(deep=True)
    prepare_ratings(working)
    prepare_starts(working, params.start_mode, params.start_overrides)
    working.orders = [with_duration(order, params.variable_duration, synthesize=True, seed=params.seed) for order in working.orders]
    if params.objective == "rating_priority" or params.workforce_mode == "expandable":
        from planner.core.rating_solver import expand
        expand(working)
    return working
