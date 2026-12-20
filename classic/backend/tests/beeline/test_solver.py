"""Оптимизатор на OR-Tools (DESIGN.md §6)."""

from __future__ import annotations

import pytest

from planner.core import baseline, metrics, solver
from planner.core.models import PlanParams
from planner_beeline.models import Priority, Skill, Transport
from planner.core.validate import Geo, evaluate
from planner.infra import scenario_store as store
from planner_beeline.paths import SCENARIOS_DIR
from tests.beeline.conftest import make_worker, make_job, make_scenario

FAST = PlanParams(objective="min_workers", time_limit_s=2)


@pytest.fixture(scope="module")
def real():
    data = [s for s in store.load_all(SCENARIOS_DIR) if s.workers]
    if not data:
        pytest.skip("сценарии ещё не собраны")
    return data



@pytest.mark.parametrize("region", ["vostok", "yugo-vostok", "yugocentr"])
def test_real_region_is_solved_and_valid(real, region):
    scenario = next(s for s in real if s.id == region)
    geo = Geo(scenario)
    plan = solver.plan(scenario, geo, PlanParams(objective="min_workers", time_limit_s=5))
    _, violations = evaluate(geo, {r.worker_id: r.job_ids for r in plan.routes})
    assert not violations
    assert plan.metrics.assigned > 0



@pytest.mark.parametrize("region", ["vostok", "yugo-vostok", "yugocentr"])
def test_beats_baseline_on_real_data(real, region):
    """Главное обещание решения: на тех же данных мы не хуже жадного варианта."""
    scenario = next(s for s in real if s.id == region)
    geo = Geo(scenario)
    ours = solver.plan(scenario, geo, PlanParams(objective="min_workers", time_limit_s=5))
    base = baseline.plan(scenario, geo)
    assert ours.metrics.assigned > base.metrics.assigned
    assert ours.metrics.distance_per_job_km < base.metrics.distance_per_job_km



def test_priority_job_is_emergency_then_connection_then_the_rest():
    """Авария → Подключение → Ремонт и дозаказ (ответ экспертов, п.15).

    Раньше дозаказ шёл в одном ярусе с подключением, потому что выполняется
    тем же навыком. Эксперты поставили его к ремонту: при дефиците ресурсов
    он уступает подключению.
    """
    from planner.core.solver import _drop_penalty
    from planner_beeline.normatives import classify

    penalties = {}
    for label, (work_type, hd) in {
        "авария": ("Глобальная проблема", "Авария"),
        "подключение": ("Подключение", "Конвергенция абонента"),
        "дозаказ": ("Дозаказ", "Дозаказ оборудования"),
        "ремонт": ("Локальная заявка", "Нет линка"),
    }.items():
        norm = classify(work_type, hd)
        job = make_job(label, 1, norm.skill, duration=norm.service_min)
        job = job.model_copy(update={"priority": norm.priority, "priority_tier": norm.priority_tier})
        penalties[label] = _drop_penalty(Geo(make_scenario([job], [])), job)

    assert penalties["авария"] > penalties["подключение"] > penalties["дозаказ"]
    assert penalties["дозаказ"] == penalties["ремонт"], "дозаказ и ремонт — один ярус"
