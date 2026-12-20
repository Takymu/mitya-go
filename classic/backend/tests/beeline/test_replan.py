"""Перепланирование после события (DESIGN.md §9, ТЗ §2.1.6)."""

from __future__ import annotations

import pytest

from planner.core import replan, solver
from planner_beeline.events import make_incident
from planner.core.models import (
    JobCancelledEvent,
    WorkerUnavailableEvent,
    PlanParams,
    JobAddedEvent,
)
from planner_beeline.models import Priority, Skill
from planner.core.timeutil import hhmm_to_min
from planner.core.validate import Geo, evaluate
from planner.infra import scenario_store as store
from planner_beeline.paths import SCENARIOS_DIR
from tests.beeline.conftest import at_km, make_worker, make_job, make_scenario

FAST = PlanParams(objective="min_workers", time_limit_s=2)


def test_replan_on_real_region():
    scenarios = [s for s in store.load_all(SCENARIOS_DIR) if s.id == "vostok"]
    if not scenarios:
        pytest.skip("сценарии ещё не собраны")
    scenario = scenarios[0]
    geo = Geo(scenario)
    plan = solver.plan(scenario, geo, PlanParams(objective="min_workers", time_limit_s=4))

    working = scenario.model_copy(deep=True)
    target = next(
        stop.job_id for route in plan.routes for stop in route.stops if stop.arrival > "13:00"
    )
    new_plan, diff = replan.replan(
        working,
        plan,
        JobCancelledEvent(time="13:00", job_id=target),
        Geo(working),
        PlanParams(objective="min_workers", time_limit_s=4),
    )
    _, violations = evaluate(
        Geo(working), {r.worker_id: r.job_ids for r in new_plan.routes}
    )
    assert not violations
    assert diff.locked_stops > 0
    assert new_plan.plan_explanation
