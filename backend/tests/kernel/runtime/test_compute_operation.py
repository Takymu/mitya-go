import json
import sys
import threading
import time
from dataclasses import replace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from planner.kernel.changes import Actor, CommandCall, Committed, Put
from planner.kernel.messages import message
from planner.kernel.records import Plan, PositionFact, StatusFact
from planner.kernel.runtime import commands, day, http
from planner.kernel.runtime.read import answer
from tests.kernel.runtime import test_end_to_end as end_to_end
from planner.kernel.settings import Layer
from tests.kernel.runtime.test_end_to_end import CLOCK, DAY, DEPOT, DISPATCHER, PLUGINS, module

runtime = end_to_end.runtime
selected = end_to_end.selected
NOTE = PositionFact("e2", 36000, DEPOT)


def serve(runtime):
    app = FastAPI()
    app.include_router(http.router(runtime, commands.operations(runtime)))
    return TestClient(app, headers={"X-Session": "s1"})


@pytest.fixture
def client(runtime):
    return serve(runtime)


def computed(client, before_end=None, **fields):
    body = {"name": "kernel.compute", "day_id": DAY.id, "request_id": "c1"} | fields
    started = client.post("/api/operations/kernel.compute", json=body).json()
    if before_end:
        before_end(started["id"])
    deadline = time.monotonic() + 5
    state = started
    while state["state"] == "running" and time.monotonic() < deadline:
        time.sleep(0.005)
        state = client.get(f"/api/operations/{started['id']}").json()
    return state


def test_compute_from_scratch_commits_a_new_plan_and_names_it(runtime, client):
    state = computed(client)

    committed = Committed.model_validate_json(state["result"])
    plan = runtime.store.records(DAY.id).get(Plan, committed.plan_id)
    entry = runtime.store.journal(DAY.id)[-1]
    assert state["state"] == "done"
    assert (committed.day_id, committed.version, committed.seq) == (DAY.id, plan.version, entry.seq)
    assert entry.action == "kernel.commit" and plan.parent_id is None and plan.status == "draft"
    assert answer(runtime, DISPATCHER, "kernel.plan", {"day_id": DAY.id}).plan is None
    assert plan.name == "План 08:00"


def test_the_before_command_answers_of_a_compute_are_written_with_its_plan(runtime, monkeypatch):
    noting = module("toy-note", lambda api: api.on("before:command", lambda moment, view: [Put(NOTE)]))
    monkeypatch.setitem(sys.modules, noting.__name__, noting)
    client = serve(replace(runtime, deployer=Layer(name="deployer", plugins=(*PLUGINS, "toy-note"))))

    state = computed(client)

    commit, note = runtime.store.journal(DAY.id)[-2:]
    assert state["state"] == "done" and Committed.model_validate_json(state["result"]).seq == commit.seq
    assert commit.action == "kernel.commit" and note.changes == (Put(NOTE),)
    assert (note.action, note.actor, note.cause) == ("before:command", Actor("plugin", "toy-note"), commit.seq)


def test_compute_from_a_base_plan_takes_the_settings_overrides(runtime, client, selected):
    overrides = {"settings": {"kernel": {"seed": 7}}}

    state = computed(client, plan_id=selected.id, expected_version=selected.version, args=overrides)

    plan = runtime.store.records(DAY.id).get(Plan, json.loads(state["result"])["plan_id"])
    assert plan.id != selected.id and plan.parent_id == selected.id
    assert plan.status == "draft"
    assert answer(runtime, DISPATCHER, "kernel.plan", {"day_id": DAY.id}).plan.id == selected.id
    assert plan.params.settings["kernel"]["seed"] == 7 and plan.seed == 7


def test_compute_keeps_no_settings_of_plugins_outside_its_set(runtime, client):
    state = computed(client, args={"settings": {"junk": {"blob": "x" * 1000}}})

    plan = runtime.store.records(DAY.id).get(Plan, json.loads(state["result"])["plan_id"])
    assert "junk" not in plan.params.settings and "kernel" in plan.params.settings


def test_compute_arguments_off_the_layer_schema_are_422_and_start_nothing(runtime, client):
    response = client.post(
        "/api/operations/kernel.compute",
        json={"name": "kernel.compute", "day_id": DAY.id, "request_id": "c1", "args": {"plugin": ["x"]}},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == {"key": "kernel.request.invalid", "params": {"fields": ["args.plugin"]}}
    assert client.get("/api/notifications").json() == []


def test_a_compute_with_more_plugins_than_a_set_holds_is_422_and_starts_nothing(client):
    plugins = [f"x{index}" for index in range(commands.MAX_PLUGINS + 1)]
    body = {"name": "kernel.compute", "day_id": DAY.id, "request_id": "c1", "args": {"plugins": plugins}}

    response = client.post("/api/operations/kernel.compute", json=body)

    assert response.status_code == 422
    assert response.json()["detail"]["params"]["fields"] == ["args.plugins"]


def test_a_cancelled_compute_commits_nothing(runtime, client, monkeypatch):
    searching = threading.Event()

    def wait(attempt, view):
        searching.set()
        while not view.cancel.is_set():
            time.sleep(0.001)
        return attempt()

    waiting = module("toy-wait", lambda api: api.add("strategy", wait))
    monkeypatch.setitem(sys.modules, waiting.__name__, waiting)

    def cancel(operation_id):
        searching.wait(5)
        client.post(f"/api/operations/{operation_id}/cancel")

    state = computed(client, before_end=cancel, args={"plugins": [*PLUGINS, "toy-wait"]})

    assert state["state"] == "cancelled" and state["message"]["key"] == "kernel.cancelled"
    assert list(runtime.store.records(DAY.id).all(Plan)) == []


@pytest.mark.parametrize("at", [None, 100])
def test_compute_plans_from_the_day_clock_when_the_client_minute_is_missing_or_earlier(runtime, at):
    afternoon = replace(runtime, clock=lambda: "2026-10-19T14:00:00+03:00")
    done = [Put(StatusFact("e2", "o1", "started", 34000)), Put(StatusFact("e2", "o1", "finished", 36000))]
    runtime.store.apply(DAY.id, DISPATCHER, "toy-edit.mark", done, CLOCK)

    state = computed(serve(afternoon), at=at)

    plan = runtime.store.records(DAY.id).get(Plan, json.loads(state["result"])["plan_id"])
    assert plan.planned_from == 14 * 60
    assert plan.routes["e2"][0] == "o1" and "o1" not in plan.routes["e1"]


def test_compute_from_a_base_plan_that_changed_since_the_client_saw_it_fails_with_a_conflict(runtime, client, selected):
    commands.execute(runtime, end_to_end.move_call(selected), DISPATCHER)

    state = computed(client, plan_id=selected.id, expected_version=selected.version)

    assert state["state"] == "failed" and state["message"]["key"] == "kernel.conflict"
    assert [plan.id for plan in runtime.store.records(DAY.id).all(Plan)] == [selected.id]


def test_a_failed_compute_runs_again_under_the_same_request_id(runtime, client):
    failed = computed(client, day_id="nope")

    again = computed(client)

    assert failed["state"] == "failed" and again["state"] == "done" and again["id"] != failed["id"]


def test_two_starts_of_one_compute_request_at_once_run_one_operation(runtime):
    operations = commands.operations(runtime)
    call = CommandCall(name="kernel.compute", day_id=DAY.id, request_id="c1")
    ids = []
    starts = [threading.Thread(target=lambda: ids.append(operations.start(call, DISPATCHER).id)) for _ in range(2)]

    with day.QUEUE:
        for thread in starts:
            thread.start()
        time.sleep(0.2)
    for thread in starts:
        thread.join(5)
    deadline = time.monotonic() + 5
    while any(operations.get(id).state == "running" for id in ids) and time.monotonic() < deadline:
        time.sleep(0.005)

    assert len(ids) == 2 and len(set(ids)) == 1
    assert len(runtime.store.records(DAY.id).all(Plan)) == 1


def test_a_compute_repeated_after_a_restart_returns_the_first_plan(runtime, client):
    first = computed(client)

    again = computed(serve(runtime))

    assert again["state"] == "done" and again["result"] == first["result"]
    assert len(list(runtime.store.records(DAY.id).all(Plan))) == 1


def test_a_compute_under_the_request_id_of_a_command_is_422(runtime, client, selected):
    commands.execute(runtime, end_to_end.move_call(selected, request_id="c1"), DISPATCHER)

    response = client.post("/api/operations/kernel.compute", json={"name": "x", "day_id": DAY.id, "request_id": "c1"})

    assert response.status_code == 422
    assert response.json()["detail"]["reasons"][0]["key"] == "kernel.request.reused"


def test_compute_progress_reaches_the_operation_state(client, monkeypatch):
    reported, release = threading.Event(), threading.Event()

    def halfway(attempt, view):
        view.report(0.5, message("toy-halfway", "searching"))
        reported.set()
        release.wait(5)
        return attempt()

    slow = module("toy-halfway", lambda api: api.add("strategy", halfway))
    monkeypatch.setitem(sys.modules, slow.__name__, slow)

    def look(operation_id):
        reported.wait(5)
        seen.append(client.get(f"/api/operations/{operation_id}").json())
        release.set()

    seen = []
    state = computed(client, before_end=look, args={"plugins": [*PLUGINS, "toy-halfway"]})

    assert state["state"] == "done"
    assert seen[0]["progress"] >= 0.5
    assert seen[0]["message"]["key"] == "kernel.compute.progress"
    assert seen[0]["message"]["params"] == {"name": "Меньший пробег", "index": 1, "total": 1, "remaining_s": 10}
