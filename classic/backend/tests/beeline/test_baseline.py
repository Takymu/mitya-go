"""Базовый вариант из ТЗ §2.3 и метрики сравнения."""

from __future__ import annotations

import pytest

from planner.core import baseline, metrics
from planner.core.models import ReasonCode
from planner_beeline.models import Skill, Transport
from planner.core.validate import Geo, evaluate
from planner.infra import scenario_store as store
from planner_beeline.paths import SCENARIOS_DIR
from planner_beeline.texts import TEXTS
from tests.beeline.conftest import make_worker, make_job, make_scenario


@pytest.fixture(scope="module")
def real_scenarios():
    data = [s for s in store.load_all(SCENARIOS_DIR) if s.workers]
    if not data:
        pytest.skip("сценарии ещё не собраны")
    return data



def test_baseline_runs_on_real_data(real_scenarios):
    for scenario in real_scenarios:
        plan = baseline.plan(scenario)
        assert plan.kind == "baseline"
        assert plan.metrics.jobs_total == len(scenario.jobs)
        assert plan.metrics.assigned + plan.metrics.unassigned == len(scenario.jobs)



def test_baseline_leaves_room_for_improvement(real_scenarios):
    """Если бы жадность справлялась идеально, сравнивать было бы не с чем."""
    for scenario in real_scenarios:
        plan = baseline.plan(scenario)
        assert plan.metrics.unassigned > 0, scenario.id



def test_extra_workers_estimate_is_sane(real_scenarios):
    for scenario in real_scenarios:
        plan = baseline.plan(scenario)
        assert 0 < plan.metrics.extra_workers_needed <= plan.metrics.unassigned
