import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from planner.kernel.changes import Block, Put
from planner.kernel.messages import message
from planner.kernel.records import Day, Plan, PositionFact, StatusFact
from planner.kernel.runtime import commands, day, http
from planner.kernel.settings import Layer
from tests.kernel.runtime import test_end_to_end as end_to_end
from tests.kernel.runtime.test_end_to_end import CLOCK, DAY, DEPOT, DISPATCHER, PLUGINS, module, stored

runtime = end_to_end.runtime
GUARD = module(
    "toy-guard",
    lambda api: api.on("before:command", lambda moment, view: Block(message("toy-guard", "device.other"))),
)


def note(moment, view):
    return [Put(PositionFact("e2", 36000, DEPOT))]


NOTE = module("toy-note", lambda api: (api.on("before:select", note), api.on("before:command", note)))


@pytest.fixture
def client(runtime):
    app = FastAPI()
    app.include_router(http.router(runtime, commands.operations(runtime)))
    return TestClient(app, headers={"X-Session": "s1"})


def draft(runtime, *plugins):
    params = day.params_for(runtime, (Layer(name="plan", plugins=(*PLUGINS, *plugins)),))
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params)
    return day.commit(runtime, request, day.compute(runtime, request))


def select(client, plan, expected_version=None, request_id="s1"):
    version = plan.version if expected_version is None else expected_version
    body = {"name": "kernel.select", "plan_id": plan.id, "expected_version": version, "request_id": request_id}
    return client.post("/api/commands", json=body)


def test_select_through_the_command_route_makes_the_draft_the_day_plan(runtime, client):
    plan = draft(runtime)

    response = select(client, plan)

    entry = runtime.store.journal(DAY.id)[-1]
    shown = client.post("/api/queries/kernel.plan", json={"day_id": DAY.id, "plan_id": plan.id}).json()
    assert response.status_code == 200
    assert response.json() == {"seq": entry.seq, "day_id": DAY.id, "plan_id": plan.id, "version": 1, "result": {}}
    assert entry.action == "kernel.select" and shown["plan"]["status"] == "selected"


def test_select_answers_with_its_own_entry_when_a_before_select_hook_writes_after_it(runtime, client, monkeypatch):
    monkeypatch.setitem(sys.modules, NOTE.__name__, NOTE)
    plan = draft(runtime, "toy-note")

    response = select(client, plan)

    entry = next(entry for entry in runtime.store.journal(DAY.id) if entry.action == "kernel.select")
    assert response.status_code == 200 and response.json()["seq"] == entry.seq
    assert [(later.action, later.cause) for later in runtime.store.journal(DAY.id, entry.seq)] == [
        ("before:select", entry.seq),
        ("before:command", entry.seq),
    ]


def test_a_repeated_select_returns_the_same_answer_without_a_new_entry(runtime, client):
    plan = draft(runtime)
    first = select(client, plan)
    entries = len(runtime.store.journal(DAY.id))

    again = select(client, plan)

    assert first.status_code == again.status_code == 200 and again.json() == first.json()
    assert len(runtime.store.journal(DAY.id)) == entries


def test_select_of_a_version_the_client_did_not_see_is_a_conflict(runtime, client):
    plan = draft(runtime)

    response = select(client, plan, expected_version=0)

    assert response.status_code == 409 and response.json()["detail"]["reason"]["key"] == "kernel.conflict"
    assert stored(runtime, plan.id).status == "draft"


def test_select_after_a_new_fact_is_a_stale_basis(runtime, client):
    plan = draft(runtime)
    runtime.store.apply(DAY.id, DISPATCHER, "toy-edit.mark", [Put(StatusFact("e1", "o1", "started", 36000))], CLOCK)

    response = select(client, plan)

    assert response.status_code == 409 and response.json()["detail"]["reason"]["key"] == "kernel.basis.stale"
    assert stored(runtime, plan.id).status == "draft"


def test_a_before_command_guard_blocks_select(runtime, client, monkeypatch):
    monkeypatch.setitem(sys.modules, GUARD.__name__, GUARD)
    plan = draft(runtime, "toy-guard")

    response = select(client, plan)

    assert response.status_code == 422
    assert response.json()["detail"]["reasons"] == [{"key": "toy-guard.device.other", "params": {}}]
    assert stored(runtime, plan.id).status == "draft"


def test_restart_through_the_command_route_opens_a_new_run_with_the_accepted_plan_selected(runtime, client):
    accepted = draft(runtime)
    day.select(runtime, DISPATCHER, accepted.id)

    response = client.post("/api/commands", json={"name": "kernel.restart", "day_id": DAY.id, "request_id": "r1"})

    run_id = response.json()["day_id"]
    carried = [plan for plan in runtime.store.records(run_id).all(Plan) if plan.status == "selected"]
    assert response.status_code == 200 and run_id != DAY.id
    assert runtime.store.records(run_id).get(Day, run_id).run_of == DAY.id
    assert len(carried) == 1 and carried[0].routes == accepted.routes and carried[0].id != accepted.id
    assert stored(runtime, accepted.id).status == "selected"


def test_restart_of_a_day_without_an_accepted_plan_opens_a_run_without_a_selected_plan(runtime, client):
    response = client.post("/api/commands", json={"name": "kernel.restart", "day_id": DAY.id, "request_id": "r1"})

    run_id = response.json()["day_id"]
    assert response.status_code == 200
    assert [plan for plan in runtime.store.records(run_id).all(Plan) if plan.status == "selected"] == []


def test_a_repeated_restart_opens_no_second_run(runtime, client):
    body = {"name": "kernel.restart", "day_id": DAY.id, "request_id": "r1"}

    first = client.post("/api/commands", json=body).json()
    again = client.post("/api/commands", json=body).json()

    assert again == first and len(runtime.store.days()) == 2


def test_restart_of_an_unknown_day_is_rejected(client):
    response = client.post("/api/commands", json={"name": "kernel.restart", "day_id": "nope", "request_id": "r1"})

    assert response.status_code == 422 and response.json()["detail"]["reasons"][0]["key"] == "kernel.day.missing"


def test_a_plugin_query_fills_the_schedule_cache_under_the_command_queue(runtime, client, monkeypatch):
    day.select(runtime, DISPATCHER, draft(runtime).id)
    schedule = day.schedule
    owned = []
    monkeypatch.setattr(day, "schedule", lambda *args: owned.append(day.QUEUE._is_owned()) or schedule(*args))

    response = client.post("/api/queries/toy-edit.routes", json={"day_id": DAY.id})

    assert response.status_code == 200 and owned and all(owned)
