"""Объяснения решений (DESIGN.md §10)."""

from __future__ import annotations

import pytest

from planner.core import baseline, explain, reasons, solver
from planner.core.models import PlanParams, ReasonCode
from planner_beeline.models import Skill, Transport
from planner.core.validate import Geo
from planner.infra import scenario_store as store
from planner_beeline.paths import SCENARIOS_DIR
from tests.beeline.conftest import make_worker, make_job, make_scenario

FAST = PlanParams(objective="min_workers", time_limit_s=2)


def test_explanations_on_real_region():
    scenarios = [s for s in store.load_all(SCENARIOS_DIR) if s.id == "vostok"]
    if not scenarios:
        pytest.skip("сценарии ещё не собраны")
    scenario = scenarios[0]
    geo = Geo(scenario)
    plan = solver.plan(scenario, geo, PlanParams(objective="min_workers", time_limit_s=5))
    explain.attach(geo, plan)

    assert plan.plan_explanation
    assert len(plan.explanations) == plan.metrics.assigned
    for unassigned in plan.unassigned:
        assert unassigned.reason and unassigned.reason_code
    # Карточка не должна разрастаться в простыню (Q&A, блок 12).
    for card in plan.explanations.values():
        assert len(card["alternatives"]) <= explain.MAX_ALTERNATIVES + 1
