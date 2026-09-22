"""Базовый вариант из ТЗ §2.3 и метрики сравнения."""

from __future__ import annotations

import pytest

from planner.core import baseline, metrics
from planner.core.models import ReasonCode
from planner_beeline.models import Skill, Transport
from planner.core.validate import Geo, evaluate
from planner.infra import scenario_store as store
from planner_beeline.texts import TEXTS
from tests.conftest import make_worker, make_job, make_scenario


def test_assigns_to_first_suitable_worker_in_job():
    """ТЗ §2.3: первый по порядку во входных данных подходящий инженер."""
    jobs = [make_job("A", 1), make_job("B", 2)]
    workers = [make_worker("E01"), make_worker("E02")]
    plan = baseline.plan(make_scenario(jobs, workers))
    assert plan.assignment == {"A": "E01", "B": "E01"}, "второй инженер берётся только при отказе первого"


def test_visit_job_equals_assignment_job():
    jobs = [make_job("FAR", 8), make_job("NEAR", 1)]
    plan = baseline.plan(make_scenario(jobs, [make_worker("E01")]))
    assert plan.routes[0].job_ids == ["FAR", "NEAR"], "базовый вариант не переставляет заявки"


def test_skips_worker_without_skill():
    jobs = [make_job("C", 1, Skill.CONNECTION, duration=70)]
    workers = [make_worker("E01", [Skill.LOCAL]), make_worker("E02", [Skill.CONNECTION])]
    assert baseline.plan(make_scenario(jobs, workers)).assignment == {"C": "E02"}


def test_skips_worker_without_required_transport():
    jobs = [make_job("F", 1, required_transport=Transport.CAR)]
    workers = [
        make_worker("E01", [Skill.LOCAL], Transport.FOOT),
        make_worker("E02", [Skill.LOCAL], Transport.CAR),
    ]
    assert baseline.plan(make_scenario(jobs, workers)).assignment == {"F": "E02"}


def test_unassigned_jobs_get_a_reason():
    jobs = [make_job("C", 1, Skill.CONNECTION, duration=70)]
    plan = baseline.plan(make_scenario(jobs, [make_worker("E01", [Skill.LOCAL])]))
    assert plan.assignment == {}
    assert len(plan.unassigned) == 1
    assert plan.unassigned[0].reason_code is ReasonCode.INCOMPATIBLE
    assert plan.unassigned[0].params == {"constraint": "skill"}
    assert "навык" in plan.unassigned[0].reason


def test_plan_is_always_feasible(toy):
    plan = baseline.plan(toy)
    geo = Geo(toy)
    _, violations = evaluate(geo, {r.worker_id: r.job_ids for r in plan.routes})
    assert not violations


def test_is_deterministic(toy):
    first = baseline.plan(toy)
    second = baseline.plan(toy)
    assert first.assignment == second.assignment
    assert first.metrics.model_dump() == second.metrics.model_dump()


def test_every_job_is_either_assigned_or_explained(toy):
    plan = baseline.plan(toy)
    covered = set(plan.assignment) | {u.job_id for u in plan.unassigned}
    assert covered == {o.id for o in toy.jobs}


# --------------------------------------------------------------- метрики


def test_metrics_count_only_used_workers(toy):
    plan = baseline.plan(toy)
    used = {r.worker_id for r in plan.routes if r.stops}
    assert plan.metrics.workers_used == len(used)
    assert set(plan.metrics.distance_by_worker) == used


def test_distance_total_equals_sum_by_worker(toy):
    m = baseline.plan(toy).metrics
    assert m.distance_total_km == pytest.approx(sum(m.distance_by_worker.values()), abs=0.05)


def test_metrics_track_urgent_jobs(toy):
    m = baseline.plan(toy).metrics
    assert m.urgent_total == 1
    assert 0 <= m.urgent_assigned <= 1


def test_compare_marks_direction_correctly():
    a = metrics.Metrics(workers_used=8, distance_total_km=70.0, assigned=58, unassigned=3)
    b = metrics.Metrics(workers_used=11, distance_total_km=96.0, assigned=55, unassigned=6)
    rows = {row.key: row for row in metrics.compare(a, b, TEXTS)}
    assert rows["workers_used"].better is True  # меньше — лучше
    assert rows["distance_total_km"].better is True
    assert rows["assigned"].better is True  # больше — лучше
    assert rows["unassigned"].better is True

    worse = {row.key: row for row in metrics.compare(b, a, TEXTS)}
    assert worse["workers_used"].better is False
    assert worse["assigned"].better is False


def test_compare_marks_equal_as_neutral():
    same = metrics.Metrics(workers_used=5)
    assert all(row.better is None for row in metrics.compare(same, same, TEXTS))


def test_comparison_table_lists_mandatory_metrics_first():
    text = metrics.comparison_table(metrics.Metrics(), metrics.Metrics(), TEXTS)
    lines = [line for line in text.splitlines() if line.strip()]
    assert "Задействовано инженеров" in lines[2]
    assert "Суммарный пробег" in lines[3]


def test_is_better_follows_lexicographic_objective():
    more_jobs = metrics.Metrics(assigned=60, workers_used=12, distance_total_km=200.0)
    fewer_jobs = metrics.Metrics(assigned=59, workers_used=5, distance_total_km=50.0)
    assert metrics.is_better(more_jobs, fewer_jobs), "заявки важнее числа инженеров"

    fewer_people = metrics.Metrics(assigned=60, workers_used=8, distance_total_km=300.0)
    shorter = metrics.Metrics(assigned=60, workers_used=9, distance_total_km=100.0)
    assert metrics.is_better(fewer_people, shorter), "инженеры важнее пробега"


# ------------------------------------------------- на реальных сценариях


@pytest.fixture(scope="module")
def real_scenarios():
    data = [s for s in store.load_all() if s.workers]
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
