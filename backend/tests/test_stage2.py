"""Только критические инварианты второго этапа: время, исполнитель, аварийный путь."""

import pytest

from .conftest import make_engineer, make_order, make_scenario
from planner.core import personnel, solver
from planner.core.duration import with_duration
from planner.core.models import ObjectFactors, Plan, PlanParams, Skill, UrgentOrderEvent
from planner.core.preparation import prepare
from planner.core.replan import replan
from planner.core.timeutil import hhmm_to_min, min_to_hhmm
from planner.core.validate import Geo, evaluate


def test_complexity_changes_work_only_and_does_not_accumulate():
    order = make_order("A", 0, Skill.CONNECTION, duration=70)
    order.base_tech_min, order.base_docs_min = 60, 10
    order.object_factors = ObjectFactors(floor=12, elevator=False, wiring="complex", gigabit=True)
    adjusted = with_duration(order)
    assert adjusted.duration_min == 109  # ceil(60 * 1.65 + 10), документы без коэффициента
    assert with_duration(adjusted).duration_min == 109
    assert with_duration(adjusted, enabled=False).duration_min == 70
    scenario = make_scenario([adjusted], [make_engineer("E")])
    scenario.engineers[0].skills.append(Skill.CONNECTION)
    routes, violations = evaluate(Geo(scenario), {"E": ["A"]})
    assert not violations
    assert routes[0].stops[0].finish == "11:49"


def test_feedback_is_one_persistent_review_of_actual_performer(tmp_path, monkeypatch):
    monkeypatch.setattr(personnel, "PERSONNEL_PATH", tmp_path / "personnel.json")
    scenario = make_scenario([make_order("A", 0)], [make_engineer("E"), make_engineer("F")])
    first, other = scenario.engineers
    first.workforce_id = other.workforce_id = "toy"
    work = personnel.complete(scenario, "A", first, "11:00", "p1")
    personnel.leave_feedback(work["id"], 1)
    personnel.leave_feedback(work["id"], 5, "updated")
    assert personnel.rating(first)["count"] == 1
    assert personnel.rating(first)["score"] == pytest.approx(25 / 6, abs=1e-6)
    assert personnel.rating(other)["count"] == 0
    assert personnel.completion(scenario, "A")["engineer_id"] == "E"
    with pytest.raises(ValueError):
        personnel.complete(scenario, "A", other, "12:00", "p2")


def test_demo_rating_endpoint_lists_every_review_it_counts(isolated_store):
    from fastapi.testclient import TestClient
    from planner.api.app import app
    from planner.api.store import PlanRecord
    from planner.ingest.store import load

    scenario = load("demo")
    personnel.prepare_ratings(scenario)
    isolated_store.put(PlanRecord(plan=Plan(id="reviews-demo", scenario_id=scenario.id), scenario=scenario))
    client = TestClient(app)

    for engineer in scenario.engineers:
        response = client.get(f"/api/plans/reviews-demo/engineers/{engineer.id}/rating")

        assert response.status_code == 200
        summary = response.json()
        assert summary["count"] == engineer.rating_count == len(summary["reviews"])
        assert summary["reviews"] == [{"stars": stars} for stars in reversed(personnel.seed_reviews(engineer))]


def test_rating_lists_newest_feedback_then_all_history_without_inventing_metadata():
    engineer = make_engineer("E01")
    engineer.workforce_id = "vostok"
    feedback = [
        {"person_key": "vostok:E01", "stars": 5, "comment": "вчера", "order_id": "A", "updated_at": "2026-10-19T12:00:00+03:00"},
        {"person_key": "vostok:E01", "stars": 4, "comment": "сегодня", "order_id": "B", "updated_at": "2026-10-20T12:00:00+03:00"},
        {"person_key": "vostok:E01", "stars": 2, "comment": "позавчера", "order_id": "C", "updated_at": "2026-10-18T12:00:00+03:00"},
        {"person_key": "vostok:E02", "stars": 1, "updated_at": "2026-10-20T13:00:00+03:00"},
    ]

    summary = personnel.rating(engineer, {"feedback": dict(enumerate(feedback))})

    history = [{"stars": stars} for stars in reversed(personnel.seed_reviews(engineer))]
    assert summary["count"] == len(summary["reviews"]) == len(history) + 3
    assert summary["feedback_count"] == 3
    assert summary["synthetic_count"] == len(history)
    assert summary["reviews"] == [feedback[1], feedback[0], feedback[2], *history]


def test_withdraw_feedback_recalculates_rating_without_removing_completion(tmp_path, monkeypatch):
    monkeypatch.setattr(personnel, "PERSONNEL_PATH", tmp_path / "personnel.json")
    scenario = make_scenario([make_order("A", 0), make_order("B", 0)], [make_engineer("E")])
    engineer = scenario.engineers[0]
    engineer.workforce_id = "toy"
    first = personnel.complete(scenario, "A", engineer, "11:00", "p1")
    second = personnel.complete(scenario, "B", engineer, "12:00", "p1")
    personnel.leave_feedback(first["id"], 1, "withdrawn")
    personnel.leave_feedback(second["id"], 5, "kept")

    personnel.withdraw_feedback(first["id"])

    assert personnel.feedback_for(first["id"]) is None
    assert personnel.completion(scenario, "A") == first
    summary = personnel.rating(engineer)
    assert summary["count"] == summary["feedback_count"] == 1
    assert summary["average"] == 5
    assert summary["score"] == pytest.approx(25 / 6, abs=1e-6)
    assert [review["completion_id"] for review in summary["reviews"]] == [second["id"]]
    personnel.withdraw_feedback(first["id"])
    personnel.withdraw_feedback(second["id"])
    assert personnel.rating(engineer)["count"] == 0
    assert personnel.rating(engineer)["score"] == 4
    personnel.leave_feedback(first["id"], 3)
    assert personnel.rating(engineer)["count"] == 1


def test_withdraw_feedback_api_preserves_completion(tmp_path, monkeypatch):
    import asyncio
    import httpx
    from planner.api.app import app

    monkeypatch.setattr(personnel, "PERSONNEL_PATH", tmp_path / "personnel.json")
    scenario = make_scenario([make_order("A", 0)], [make_engineer("E")])
    work = personnel.complete(scenario, "A", scenario.engineers[0], "11:00", "p1")
    personnel.leave_feedback(work["id"], 1)

    async def withdraw():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            response = await client.delete(f"/api/completions/{work['id']}/feedback")
            assert response.status_code == 200
            assert response.json() == {"feedback": None}
            repeated = await client.delete(f"/api/completions/{work['id']}/feedback")
            assert repeated.status_code == 200
            missing = await client.delete("/api/completions/missing/feedback")
            assert missing.status_code == 409

    asyncio.run(withdraw())
    assert personnel.feedback_for(work["id"]) is None
    assert personnel.completion(scenario, "A") == work


@pytest.mark.parametrize("onsite", [False, True])
def test_emergency_first_visit_keeps_actual_work_and_spent_travel(onsite, monkeypatch):
    from planner.core import geometry
    def no_network(*args, **kwargs):
        raise AssertionError("Dispatch must not fetch road geometry")
    monkeypatch.setattr(geometry, "fetch_line", no_network)
    monkeypatch.setattr(geometry, "_cached_line", lambda *args: None)
    order = make_order("A", 10, window=("09:00", "17:00"), duration=40)
    engineer = make_engineer("E", [Skill.LOCAL, Skill.EMERGENCY])
    scenario = make_scenario([order], [engineer])
    geo = Geo(scenario)
    routes, _ = evaluate(geo, {"E": ["A"]})
    stop = routes[0].stops[0]
    stop.travel_path = []  # старый снимок без сохранённой геометрии
    source = Plan(id="source", scenario_id=scenario.id, planned_from="09:00", routes=routes)
    at = hhmm_to_min(stop.start) + 5 if onsite else 9 * 60 + 5
    urgent = make_order("U", 2, Skill.EMERGENCY, (min_to_hhmm(at), "17:00"), duration=20)
    after, _ = replan(scenario, source, UrgentOrderEvent(time=min_to_hhmm(at), order=urgent),
                      geo, PlanParams(objective="min_distance", time_limit_s=1, no_improve_s=1))
    route = after.routes_by_engineer["E"]
    if onsite:
        assert route.stops[0].model_dump(exclude={"locked"}) == stop.model_dump(exclude={"locked"})
        assert route.stops[1].order_id == "U"
        assert route.stops[1].departure >= stop.finish
    else:
        assert route.stops[0].order_id == "U"
        assert route.stops[0].departure == "09:05"
        assert route.stops[0].travel_origin is not None
        assert route.travel_history[0].travel_min == 5
        assert route.travel_history[0].interrupted_order_id == "A"
        assert route.distance_km == pytest.approx(sum(s.travel_km for s in route.stops) + sum(t.distance_km for t in route.travel_history), abs=.03)
    assert after.event_history == [after.event]


def test_rating_reserve_covers_simultaneous_work_with_separate_specialists(tmp_path, monkeypatch):
    monkeypatch.setattr(personnel, "PERSONNEL_PATH", tmp_path / "personnel.json")
    scenario = make_scenario([make_order(str(i), 0, window=("09:00", "09:05"), duration=90) for i in range(4)], [make_engineer("E")])
    scenario.id = "reserve-proof"
    params = PlanParams(objective="rating_priority", time_limit_s=5)
    scenario = prepare(scenario, params)
    plan = solver.plan(scenario, params=params)
    assert plan.metrics.assigned == 4
    assert plan.metrics.engineers_used == 4
    assert plan.metrics.rating_by_tier["excellent"] >= 1
    assert plan.metrics.rating_by_tier["good"] >= 1  # отличный резерв занят, нужен хороший
    assert not plan.diagnostics["technical_limit_reached"]


def test_rating_mode_places_a_pinned_order_before_a_higher_tier():
    from planner.core import rating_solver
    window = ("10:00", "11:00")
    connection = make_order("CONN", 1, Skill.CONNECTION, window, duration=55).model_copy(update={"priority_tier": 2})
    repair = make_order("REP", 12, Skill.LOCAL, window, duration=55)
    scenario = make_scenario([connection, repair], [make_engineer("E01", [Skill.LOCAL, Skill.CONNECTION])])
    params = PlanParams(objective="rating_priority", required_orders=["REP"])

    result = rating_solver.solve(Geo(scenario), params, {}, None, {}, None)

    assert result.assignment == {"E01": ["REP"]}
    assert result.unassigned_ids == ["CONN"]
