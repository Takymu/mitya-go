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
from planner_beeline.models import Skill
from planner.core.validate import Geo, evaluate, evaluate_route
from planner.infra import scenario_store as store
from planner_beeline.paths import SCENARIOS_DIR
from tests.beeline.conftest import make_worker, make_job, make_scenario

FAST = PlanParams(objective="min_workers", time_limit_s=3)


@pytest.fixture(scope="module")
def demo():
    scenarios = [s for s in store.load_all(SCENARIOS_DIR) if s.id == "demo"]
    if not scenarios:
        pytest.skip("демо-сценарий не собран")
    return scenarios[0]



def _replan(demo, allow: bool):
    scenario = demo.model_copy(deep=True)
    geo = Geo(scenario)
    base = solver.plan(scenario, geo, PlanParams(time_limit_s=6))
    target = next(
        stop.job_id
        for route in base.routes
        for stop in route.stops
        if stop.arrival > "12:00"
    )
    working = demo.model_copy(deep=True)
    return working, replan.replan(
        working,
        base,
        JobCancelledEvent(time="12:00", job_id=target),
        Geo(working),
        PlanParams(time_limit_s=6, allow_reschedule=allow),
    )



def test_reschedule_lets_the_plan_cover_more(demo):
    """Смысл послабления: приехать позже лучше, чем не приехать вовсе."""
    _, (strict, _) = _replan(demo, allow=False)
    _, (loose, _) = _replan(demo, allow=True)
    assert loose.metrics.assigned >= strict.metrics.assigned
    assert strict.metrics.rescheduled == 0



def test_rescheduled_visits_are_marked_and_counted(demo):
    working, (plan, _) = _replan(demo, allow=True)
    late = [stop for route in plan.routes for stop in route.stops if stop.late_min > 0]
    assert len(late) == plan.metrics.rescheduled
    jobs = working.jobs_by_id
    for stop in late:
        assert stop.start > jobs[stop.job_id].window_end



def test_plan_stays_valid_under_its_own_policy(demo):
    working, (plan, _) = _replan(demo, allow=True)
    _, violations = evaluate(
        Geo(working),
        {route.worker_id: route.job_ids for route in plan.routes},
        allow_late=True,
    )
    assert not violations



def test_summary_tells_support_to_call(demo):
    _, (plan, diff) = _replan(demo, allow=True)
    if plan.metrics.rescheduled == 0:
        pytest.skip("на этом событии переносить ничего не пришлось")
    assert "поддержки" in diff.summary
    assert "предупредить" in diff.summary
