"""Отмена переносов, защита выполненной работы и восстановление после перезапуска."""

from __future__ import annotations

import importlib

import pytest
from fastapi.testclient import TestClient

from planner.api import lookup, manual, plans, saved
from planner.core import personnel
from planner.api.app import app
from planner.api.store import PlanRecord, PlanStore
from planner.core.metrics import compute
from planner.core.models import CancelOrderEvent, Plan, Skill
from planner.core.replan import freeze
from planner.core.timeutil import hhmm_to_min
from planner.core.validate import Geo, evaluate

from .conftest import make_engineer, make_order, make_scenario

store_module = importlib.import_module("planner.api.store")


@pytest.fixture
def working(isolated_store):
    storage = isolated_store
    scenario = make_scenario(
        [make_order("A", 1), make_order("B", 2), make_order("C", 3)],
        [make_engineer("E1"), make_engineer("E2")],
    )
    routes, violations = evaluate(Geo(scenario), {"E1": ["A", "B"], "E2": ["C"]})
    assert not violations
    plan = Plan(id="history-root", scenario_id=scenario.id, routes=routes, planned_from="09:00")
    plan.metrics = compute(scenario, routes, [])
    storage.put(PlanRecord(plan=plan, scenario=scenario, baseline=plan.model_copy(deep=True)))
    storage.select(plan.id)
    return TestClient(app), storage, plan


def move(client, source, engineer, operation="move-1"):
    response = client.post(f"/api/plans/{source}/manual", json={
        "order_id": "A", "engineer_id": engineer,
        "expected_plan_id": source, "operation_id": operation,
    })
    assert response.status_code == 200, response.text
    return response.json()


def test_two_undo_operations_restore_exact_snapshots(working):
    client, storage, original = working
    first = move(client, original.id, "E2")
    second = move(client, first["optimized"]["id"], "E1", "move-2")
    response = client.post(f"/api/plans/{second['undo_plan_id']}/select", json={
        "undo": True, "from_plan_id": second["optimized"]["id"],
    })
    assert response.status_code == 200, response.text
    assert response.json()["optimized"] == first["optimized"]
    response = client.post(f"/api/plans/{first['undo_plan_id']}/select", json={
        "undo": True, "from_plan_id": first["optimized"]["id"],
    })
    assert response.status_code == 200, response.text
    assert response.json()["optimized"] == original.model_dump(mode="json", by_alias=True)
    assert response.json()["undo_plan_id"] is None


def test_retry_is_idempotent_and_stale_move_is_rejected(working):
    client, storage, original = working
    moved = move(client, original.id, "E2")
    repeated = move(client, original.id, "E2")
    assert repeated["optimized"]["id"] == moved["optimized"]["id"]
    stale = client.post(f"/api/plans/{original.id}/manual", json={
        "order_id": "B", "engineer_id": "E2", "expected_plan_id": original.id,
    })
    assert stale.status_code == 409
    conflicting = client.post(f"/api/plans/{original.id}/manual", json={
        "order_id": "A", "engineer_id": None, "operation_id": "move-1",
    })
    assert conflicting.status_code == 409


def test_chosen_state_and_undo_chain_survive_process_restart(working, monkeypatch):
    client, storage, original = working
    moved = move(client, original.id, "E2")
    restarted = PlanStore()
    for module in (store_module, lookup, manual, plans, saved):
        monkeypatch.setattr(module, "store", restarted)
    restored = client.get("/api/plans/current", params={"scenario_id": original.scenario_id})
    assert restored.status_code == 200
    assert restored.json()["optimized"] == moved["optimized"]
    assert restored.json()["undo_plan_id"] == original.id
    assert restarted.get(original.id).plan.model_dump() == original.model_dump()


def test_saved_manual_plan_remaps_its_entire_parent_chain(working):
    client, storage, original = working
    first = move(client, original.id, "E2")
    second = move(client, first["optimized"]["id"], "E1", "move-2")
    brief = client.post("/api/saved", json={"plan_id": second["optimized"]["id"], "name": "История"}).json()
    response = client.post(f"/api/saved/{brief['id']}/load")
    assert response.status_code == 200, response.text
    restored = response.json()
    assert restored["optimized"]["id"] != second["optimized"]["id"]
    assert restored["undo_plan_id"] not in {original.id, first["optimized"]["id"]}
    parent = storage.get(restored["undo_plan_id"])
    assert parent.plan.routes == storage.get(first["optimized"]["id"]).plan.routes
    grandparent = storage.get(parent.plan.parent_plan_id)
    assert grandparent.plan.routes == original.routes


def test_manual_change_cannot_remove_frozen_work_and_keeps_past_times(working):
    client, storage, original = working
    record = storage.get(original.id)
    record.plan.event = CancelOrderEvent(time="10:05", order_id="unused")
    record.plan.origin = "event"
    record.plan.planned_from = "10:05"
    starts = freeze(record.geo, record.plan, hhmm_to_min("10:05")).starts
    for route in record.plan.routes:
        locked = {stop.order_id for stop in starts[route.engineer_id].locked_stops}
        for stop in route.stops:
            stop.locked = stop.order_id in locked
    storage.put(record)
    before = record.plan.routes_by_engineer["E1"].stops[0].model_dump()
    refused = client.post(f"/api/plans/{original.id}/manual", json={"order_id": "A", "engineer_id": None})
    assert refused.status_code == 409
    moved = client.post(f"/api/plans/{original.id}/manual", json={"order_id": "B", "engineer_id": "E2"})
    assert moved.status_code == 200, moved.text
    after = next(s for r in moved.json()["optimized"]["routes"] for s in r["stops"] if s["order_id"] == "A")
    assert after == before


def test_failed_disk_write_does_not_publish_a_new_plan(working, monkeypatch):
    client, storage, original = working
    def unavailable(*args, **kwargs):
        raise OSError("disk unavailable")
    monkeypatch.setattr(store_module, "write_json", unavailable)
    candidate = storage.get(original.id).plan.model_copy(update={"id": "not-published"})
    with pytest.raises(OSError):
        storage.put(PlanRecord(plan=candidate, scenario=storage.get(original.id).scenario))
    assert not storage.has(candidate.id)


def test_completed_day_can_continue_or_restart_without_losing_reviews(working, monkeypatch):
    client, storage, original = working
    scenario = storage.get(original.id).scenario
    monkeypatch.setattr(plans, "_resized_working_copy", lambda *args: scenario.model_copy(deep=True))
    request = {"scenario_id": scenario.id, "params": {"objective": "min_distance", "time_limit_s": 1, "no_improve_s": 1}}
    first = client.post("/api/plans", json=request).json()
    first_id = first["optimized"]["id"]
    route = next(r for r in first["optimized"]["routes"] if r["stops"])
    stop = route["stops"][0]
    completed = client.post(f"/api/plans/{first_id}/orders/{stop['order_id']}/complete", json={"at_time": stop["finish"]})
    assert completed.status_code == 200, completed.text
    identity = completed.json()["completion"]["id"]
    assert client.put(f"/api/completions/{identity}/feedback", json={"stars": 5}).status_code == 200
    continued = client.post("/api/plans", json={**request, "resume_plan_id": first_id, "at_time": stop["finish"]})
    assert continued.status_code == 200, continued.text
    continued = continued.json()
    assert continued["scenario"]["execution_id"] == first["scenario"]["execution_id"]
    fixed = next(r for r in continued["optimized"]["routes"] if stop["order_id"] in [s["order_id"] for s in r["stops"]])
    assert fixed["engineer_id"] == route["engineer_id"]
    kept = next(s for s in fixed["stops"] if s["order_id"] == stop["order_id"])
    assert (kept["start"], kept["finish"], kept["locked"]) == (stop["start"], stop["finish"], True)
    fresh = client.post("/api/plans", json=request)
    assert fresh.status_code == 200, fresh.text
    fresh = fresh.json()
    assert fresh["scenario"]["execution_id"] != first["scenario"]["execution_id"]
    assert fresh["execution_time"] is None
    stale = client.post(f"/api/plans/{first_id}/events", json={"type": "cancel_order", "time": "09:01", "order_id": "B"})
    assert stale.status_code == 409
    assert client.get(f"/api/plans/{fresh['optimized']['id']}/orders/{stop['order_id']}/completion").json()["completion"] is None
    early = client.post(f"/api/plans/{fresh['optimized']['id']}/events", json={"type": "cancel_order", "time": "09:01", "order_id": "B"})
    assert early.status_code == 200, early.text
    assert personnel.feedback_for(identity)["stars"] == 5
    assert personnel.completion(storage.get(first_id).scenario, stop["order_id"])["id"] == identity
    assert storage._index()["execution_log"][-1]["action"] == "start_day"


def test_event_before_the_continue_time_is_refused(isolated_store, monkeypatch):
    """Продолжение дня в 11:00 фиксирует прошлое, даже если до 11:00 никто не выезжал."""
    scenario = make_scenario(
        [make_order("C1", 1, Skill.CONNECTION, ("15:00", "19:00"), duration=60)],
        [make_engineer("M1", shift=("08:00", "17:00")), make_engineer("L1", [Skill.CONNECTION], shift=("14:00", "20:00"))],
    )
    monkeypatch.setattr(plans, "_resized_working_copy", lambda *args: scenario.model_copy(deep=True))
    client = TestClient(app)
    request = {"scenario_id": scenario.id, "params": {"objective": "min_distance", "time_limit_s": 1, "no_improve_s": 1}}
    first = client.post("/api/plans", json=request).json()
    continued = client.post("/api/plans", json={**request, "resume_plan_id": first["optimized"]["id"], "at_time": "11:00"})
    assert continued.status_code == 200, continued.text

    early = client.post(f"/api/plans/{continued.json()['optimized']['id']}/events",
                        json={"type": "cancel_order", "time": "09:00", "order_id": "C1"})

    assert early.status_code == 409, early.text
    assert "раньше уже исполненной части дня" in early.json()["detail"]
