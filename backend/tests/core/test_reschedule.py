"""Сдвиг обещанного клиенту времени при перепланировании (эксперты, п.2).

«При изменении расписания ранее озвученное клиенту время может быть
скорректировано. Коммуникация с клиентом в этом случае осуществляется
службой поддержки.» Это послабление действует только при перепланировании
и только когда включено явно: при первичном расчёте окно всегда жёсткое.
"""

from __future__ import annotations

import pytest

from planner.core import replan, solver
from planner.core.models import JobCancelledEvent, PlanParams
from planner.core.validate import Geo, evaluate, evaluate_route
from planner.infra import scenario_store as store
from tests.core.conftest import make_worker, make_job, make_scenario

FAST = PlanParams(objective="min_workers", time_limit_s=3)


def tight_day():
    """Четыре заявки в одно часовое окно на одного инженера — влезает одна."""
    window = ("10:00", "11:00")
    jobs = [
        make_job(f"O{i}", i * 2.0, "local", window, duration=50) for i in range(1, 5)
    ]
    return make_scenario(jobs, [make_worker("E01", ["local"], shift=("09:00", "20:00"))])



def test_reschedule_is_off_by_default():
    assert PlanParams().allow_reschedule is False



def test_window_is_hard_on_the_first_plan():
    """Первичный расчёт не имеет права двигать обещанное клиенту время."""
    scenario = tight_day()
    geo = Geo(scenario)
    plan = solver.plan(scenario, geo, PlanParams(time_limit_s=3, allow_reschedule=True))

    jobs = scenario.jobs_by_id
    for route in plan.routes:
        for stop in route.stops:
            assert stop.start <= jobs[stop.job_id].window_end
            assert stop.late_min == 0
    assert plan.metrics.rescheduled == 0



def test_validator_reports_a_late_start_as_a_violation_by_default():
    scenario = tight_day()
    geo = Geo(scenario)
    _, violations = evaluate_route(geo, scenario.workers[0], ["O1", "O2"])
    assert any(v.code == "WINDOW" for v in violations)



def test_validator_records_lateness_instead_when_allowed():
    scenario = tight_day()
    geo = Geo(scenario)
    route, violations = evaluate_route(
        geo, scenario.workers[0], ["O1", "O2"], allow_late=True
    )
    assert not violations, "с разрешённым переносом опоздание не нарушение"
    late = [stop for stop in route.stops if stop.late_min > 0]
    assert late, "но оно обязано быть зафиксировано"
    jobs = scenario.jobs_by_id
    for stop in late:
        expected = replan.hhmm_to_min(stop.start) - jobs[stop.job_id].window_end_min
        assert stop.late_min == expected



def test_shift_end_stays_hard_even_with_reschedule():
    """За инженера решать нельзя: конец смены не двигается ни при каких условиях."""
    job = make_job("X", 1, "local", ("17:00", "17:30"), duration=120)
    scenario = make_scenario([job], [make_worker("E01", ["local"], shift=("09:00", "18:00"))])
    _, violations = evaluate_route(
        Geo(scenario), scenario.workers[0], ["X"], allow_late=True
    )
    assert any(v.code == "SHIFT" for v in violations)
