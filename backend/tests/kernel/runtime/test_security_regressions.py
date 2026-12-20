import pytest
import threading
import json
from dataclasses import replace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from planner.kernel.changes import Actor, Block, CommandCall, Put
from planner.kernel.messages import message
from planner.kernel.records import Day, Engineer, PositionFact
from planner.kernel.runtime import commands, http
from planner.kernel.runtime.commands import Rejected, operations
from planner.plugins.engineer_link.systems import DeviceLink, link_id, own_engineer_only
from planner.plugins.field_http.intake import tracker
from planner.plugins.export import as_json
from tests.kernel.runtime.test_commands import Note, finished
from tests.kernel.runtime.world import DAY, DISPATCHER, PLAN
from tests.plugins.field_http.test_field_http import field_view


@pytest.mark.parametrize("point", ["operations", "importers"])
def test_device_is_authorized_before_background_handler(world, point):
    device = Actor("device", "phone", subject="e1")
    world.store.put(DAY.id, Engineer(id="e1", name="Engineer", mode="car"), DeviceLink(id=link_id(DAY.id, "e1"), device_id="phone", token_sha256="", issued_at="", day_id=DAY.id, engineer_id="e1"))
    world.hook("before:command" if point == "operations" else "before:import", "engineer-link", own_engineer_only)
    invoked = []
    world.add(point, "edit.background", lambda args, view: invoked.append(view.actor) or [Put(Note("n", "report"))])
    runner = operations(world.runtime)
    if point == "operations":
        call = CommandCall(name="edit.background", plan_id=PLAN.id, expected_version=PLAN.version, request_id="background")
        started = runner.start(call, device)
    else:
        started = runner.start_import("edit.background", {}, device, DAY.id)

    done = finished(runner, started.id)

    assert invoked == []
    assert done.state == "failed" and done.message == message("engineer-link", "token.command")
    assert world.store.journal(DAY.id) == ()


def test_operation_plugin_attribution_is_only_used_for_journal(world):
    actors = []
    world.hook("before:command", "guard", lambda moment, view: actors.append(view.actor))
    world.add("operations", "edit.background", lambda args, view: [Put(Note("n", "report"))])
    runner = operations(world.runtime)
    call = CommandCall(name="edit.background", plan_id=PLAN.id, expected_version=PLAN.version, request_id="background")

    done = finished(runner, runner.start(call, DISPATCHER).id)

    assert done.state == "done" and actors and set(actors) == {DISPATCHER}
    assert world.store.journal(DAY.id)[0].actor == Actor("plugin", "edit")


def test_device_authorization_is_rechecked_after_background_handler(world):
    device = Actor("device", "phone", subject="e1")
    world.store.put(DAY.id, DeviceLink(id=link_id(DAY.id, "e1"), device_id="phone", token_sha256="", issued_at="", day_id=DAY.id, engineer_id="e1"))
    world.hook("before:command", "engineer-link", own_engineer_only)

    def revoke(args, view):
        world.store.put(DAY.id, DeviceLink(id=link_id(DAY.id, "e1"), device_id="revoked", token_sha256="", issued_at="", day_id=DAY.id, engineer_id="e1"))
        return [Put(Note("n", "report"))]

    world.add("operations", "field-http.push", revoke)
    runner = operations(world.runtime)
    call = CommandCall(name="field-http.push", day_id=DAY.id, request_id="revoked", args={"engineer_id": "e1"})

    done = finished(runner, runner.start(call, device).id)

    assert done.state == "failed"
    assert world.store.records(DAY.id).get(Note, "n") is None


def test_background_operations_and_imports_share_a_bound(world, monkeypatch):
    monkeypatch.setattr(commands, "MAX_OPERATIONS", 1, raising=False)
    release = threading.Event()
    world.add("operations", "edit.wait", lambda args, view: release.wait(2) and [])
    runner = operations(world.runtime)
    call = CommandCall(name="edit.wait", day_id=DAY.id, request_id="first")
    started = runner.start(call, DISPATCHER)
    try:
        assert runner.start(call, DISPATCHER).id == started.id
        assert isinstance(runner.start(call.model_copy(update={"request_id": "second"}), DISPATCHER), Rejected)
        assert isinstance(runner.start_import("edit.import", {}, DISPATCHER, None), Rejected)
        assert world.store.days() == (DAY,)
    finally:
        release.set()
        finished(runner, started.id)


def test_completed_background_state_is_bounded_and_expires(world, monkeypatch):
    monkeypatch.setattr(commands, "MAX_COMPLETED_OPERATIONS", 1, raising=False)
    world.add("operations", "edit.done", lambda args, view: [])
    runner = operations(world.runtime)
    call = CommandCall(name="edit.done", day_id=DAY.id, request_id="first")
    first = finished(runner, runner.start(call, DISPATCHER).id)
    second = finished(runner, runner.start(call.model_copy(update={"request_id": "second"}), DISPATCHER).id)

    assert runner.get(first.id) is None
    assert first.id not in runner.cancels and first.id not in runner.secrets
    assert all(operation_id != first.id for _, operation_id in runner.started.values())
    runner.completed[second.id] -= commands.OPERATION_TTL_S + 1
    assert runner.get(second.id) is None
    assert runner.states == {} and runner.completed == {}


@pytest.mark.parametrize("engineer_id", ["e1", "e2"])
def test_tracker_intake_routes_to_the_explicit_day(world, engineer_id):
    other_day = Day(id="d2", date=DAY.date)
    world.store.day_list = (DAY, other_day)
    world.store.put(DAY.id, DAY, replace(PLAN, status="selected"), Engineer("e1", "First", "car"))
    world.store.put(other_day.id, other_day, Engineer(engineer_id, "Second", "car"))
    device = Actor("device", "phone", subject=engineer_id)
    world.add("actor", "edit.device", lambda token, view: device)
    world.add("intake", "field-http.tracker", tracker)
    app = FastAPI()
    app.include_router(http.router(world.runtime, operations(world.runtime)))
    client = TestClient(app)
    body = {"device": engineer_id, "points": [{"time": f"{DAY.date}T10:00:00+03:00", "lat": 55.7, "lon": 37.6}]}

    response = client.post("/api/intake/field-http.tracker?day_id=d2", json=body, headers={"Authorization": "Bearer test"})

    assert response.status_code == 200 and response.json()["day_id"] == other_day.id
    assert len(world.store.records(other_day.id).all(PositionFact)) == 1
    assert world.store.records(DAY.id).all(PositionFact) == ()


def test_tracker_intake_requires_a_day_when_current_days_overlap(world):
    other_day = Day(id="d2", date=DAY.date)
    world.store.day_list = (DAY, other_day)
    for day in (DAY, other_day):
        world.store.put(day.id, day, Engineer("e1", "Engineer", "car"))
    world.add("intake", "field-http.tracker", tracker)
    body = json.dumps({"device": "e1", "points": [{"time": f"{DAY.date}T10:00:00+03:00", "lat": 55.7, "lon": 37.6}]}).encode()

    rejected = commands.intake(world.runtime, "field-http.tracker", body, {}, Actor("device", "phone", subject="e1"))

    assert isinstance(rejected, Rejected)
    assert all(world.store.records(day.id).all(PositionFact) == () for day in (DAY, other_day))


def test_tracker_intake_requires_membership_in_its_destination_day(world):
    world.store.put(DAY.id, DAY, Engineer("e1", "Engineer", "car"))
    invoked = []
    world.add("intake", "edit.track", lambda body, headers, view: invoked.append(view.actor) or [])

    rejected = commands.intake(world.runtime, "edit.track", b"{}", {}, Actor("device", "phone", subject="e2"), DAY.id)

    assert isinstance(rejected, Rejected) and rejected.reasons[0].key == "kernel.intake.engineer"
    assert invoked == []


def test_tracker_intake_single_day_fallback_rejects_an_unknown_engineer(world):
    world.store.put(DAY.id, DAY, Engineer("e1", "Engineer", "car"))
    world.add("intake", "field-http.tracker", tracker)
    body = json.dumps({"device": "e1", "points": []}).encode()

    rejected = commands.intake(world.runtime, "field-http.tracker", body, {}, Actor("device", "phone", subject="e2"))

    assert isinstance(rejected, Rejected) and rejected.reasons[0].key == "field-http.foreign-device"
    assert world.store.journal(DAY.id) == ()


@pytest.mark.parametrize("routing", [{"plan_id": {}}, {"plan_id": []}, {"day_id": []}, {"day_id": 3}, {"at": True}, {"at": "60"}, {"at": 1440}])
def test_plugin_queries_validate_shared_routing_before_dispatch(world, routing):
    invoked = []
    world.add("queries", "edit.inspect", lambda args, view: invoked.append(args) or {})
    app = FastAPI()
    app.include_router(http.router(world.runtime, operations(world.runtime)))
    client = TestClient(app, raise_server_exceptions=False)

    response = client.post("/api/queries/edit.inspect", json={"day_id": DAY.id, **routing})

    assert response.status_code == 422
    assert response.json()["detail"]["key"] == "kernel.request.invalid"
    assert invoked == []


@pytest.mark.parametrize("args", [{}, {"day_id": DAY.id}])
def test_export_requires_a_resolved_plan(world, args):
    world.add("exporters", "export.json", as_json)
    app = FastAPI()
    app.include_router(http.router(world.runtime, operations(world.runtime)))
    client = TestClient(app, raise_server_exceptions=False)

    response = client.get("/api/exports/export.json", params=args)

    assert response.status_code == 404
    assert response.json()["detail"]["key"] == "kernel.export.plan-missing"


@pytest.mark.parametrize("timestamp", ["9999-12-31T23:59:59-23:59", "0001-01-01T00:00:00+23:59"])
def test_tracker_rejects_timezone_conversion_overflow(timestamp):
    body = json.dumps({"device": "e3", "points": [{"time": timestamp, "lat": 55.7, "lon": 37.6}]}).encode()

    answer = tracker(body, {}, field_view())

    assert answer == Block(message("field-http", "bad-time", value=timestamp))
