import json
import sys
import time
from collections import Counter
from dataclasses import replace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from planner.kernel.changes import Block, Put
from planner.kernel.messages import message
from planner.kernel.records import Event, Order, Plan, Point, PositionFact
from planner.kernel.runtime import commands, day, http
from planner.kernel.settings import Layer
from tests.kernel.runtime import test_end_to_end as end_to_end
from tests.kernel.runtime.test_day_steps import GUARD
from tests.kernel.runtime.test_end_to_end import CLOCK, DAY, DEPOT, DISPATCHER, PLUGINS, module, stored

runtime = end_to_end.runtime
selected = end_to_end.selected
DELAY = Event(id="ev1", at=600, kind="engineer-delayed", data={"engineer_id": "e1", "minutes": 30})
CANCEL = {"id": "ev2", "at": 600, "kind": "order-cancelled", "data": {"order_id": "o1"}}
HOOK_FACT = PositionFact("e1", 36000, DEPOT)


def serve(runtime):
    app = FastAPI()
    app.include_router(http.router(runtime, commands.operations(runtime)))
    return TestClient(app, headers={"X-Session": "s1"})


@pytest.fixture
def client(runtime):
    return serve(runtime)


def started(client, base, events, request_id="c1"):
    body = {"day_id": DAY.id, "request_id": request_id, "args": {"events": events}}
    if base is not None:
        body |= {"plan_id": base.id, "expected_version": base.version}
    return client.post("/api/operations/kernel.compute", json={"name": "kernel.compute"} | body)


def finished(client, response):
    state = response.json()
    deadline = time.monotonic() + 5
    while state["state"] == "running" and time.monotonic() < deadline:
        time.sleep(0.005)
        state = client.get(f"/api/operations/{state['id']}").json()
    return state


def computed_plan(runtime, state):
    return runtime.store.records(DAY.id).get(Plan, json.loads(state["result"])["plan_id"])


def test_a_compute_with_a_day_event_keeps_the_hook_answers_off_the_day_until_select(runtime, client, selected):
    runtime.store.apply(DAY.id, DISPATCHER, "toy-edit.fire", [Put(DELAY)], CLOCK)

    state = finished(client, started(client, selected, ["ev1"]))
    plan = computed_plan(runtime, state)
    layer = runtime.store.layer(plan.id)
    before_select = runtime.store.records(DAY.id).all(PositionFact)
    chosen = {"name": "kernel.select", "plan_id": plan.id, "expected_version": plan.version, "request_id": "s1"}
    client.post("/api/commands", json=chosen)

    assert state["state"] == "done"
    assert (plan.parent_id, plan.events, plan.origin) == (selected.id, ("ev1",), "event")
    assert Put(HOOK_FACT) in layer and before_select == ()
    assert runtime.store.records(DAY.id).all(PositionFact) == (HOOK_FACT,)


def test_a_compute_with_an_event_body_records_the_event_and_names_it_in_the_plan(runtime, client, selected):
    state = finished(client, started(client, selected, [CANCEL]))

    plan = computed_plan(runtime, state)
    entry = next(entry for entry in runtime.store.journal(DAY.id) if entry.action == "kernel.event")
    assert plan.events == ("ev2",) and entry.changes == (Put(Event(**CANCEL)),)
    assert runtime.store.records(DAY.id).get(Event, "ev2") == Event(**CANCEL)


def test_a_compute_writes_its_events_under_the_command_queue(runtime, client, selected, monkeypatch):
    publish_events = day._publish_events
    owned = []
    monkeypatch.setattr(day, "_publish_events", lambda *args: owned.append(day.QUEUE._is_owned()) or publish_events(*args))

    state = finished(client, started(client, selected, [CANCEL]))

    assert state["state"] == "done" and owned == [True]


@pytest.mark.parametrize("ending", ["cancelled", "failed"])
def test_a_compute_that_ends_without_a_plan_takes_its_events_back(runtime, monkeypatch, ending):
    def end(attempt, view):
        while ending == "cancelled" and not view.cancel.is_set():
            time.sleep(0.001)
        return attempt() if ending == "cancelled" else Block(message("toy-end", "none"))

    ender = module("toy-end", lambda api: api.add("strategy", end))
    monkeypatch.setitem(sys.modules, ender.__name__, ender)
    client = serve(replace(runtime, deployer=Layer(name="deployer", plugins=(*PLUGINS, "toy-end"))))
    response = started(client, None, [CANCEL])
    if ending == "cancelled":
        client.post(f"/api/operations/{response.json()['id']}/cancel")

    state = finished(client, response)

    assert state["state"] == ending
    assert runtime.store.records(DAY.id).get(Event, "ev2") is None


def test_an_event_body_that_rewrites_a_day_event_fails_and_keeps_the_event(runtime, client, selected):
    runtime.store.apply(DAY.id, DISPATCHER, "toy-edit.fire", [Put(DELAY)], CLOCK)

    state = finished(client, started(client, selected, [CANCEL | {"id": "ev1"}]))

    assert state["state"] == "failed"
    assert state["message"] == {"key": "kernel.event.taken", "params": {"event": "ev1"}}
    assert runtime.store.records(DAY.id).get(Event, "ev1") == DELAY
    assert runtime.store.records(DAY.id).all(Plan) == (stored(runtime, selected.id),)


def test_an_event_body_outside_the_day_is_422_and_starts_nothing(runtime, client):
    response = started(client, None, [CANCEL | {"at": 2000}])

    assert response.status_code == 422 and response.json()["detail"]["key"] == "kernel.request.invalid"
    assert client.get("/api/notifications").json() == []


def test_more_events_than_the_cap_are_422_and_start_nothing(runtime, client):
    bodies = [CANCEL | {"id": f"ev{index}"} for index in range(65)]

    response = started(client, None, bodies)

    assert response.status_code == 422 and response.json()["detail"]["params"]["fields"] == ["args.events"]
    assert client.get("/api/notifications").json() == []


def test_an_unknown_event_id_fails_the_compute_with_its_reason(runtime, client):
    state = finished(client, started(client, None, ["nope"]))

    assert state["state"] == "failed"
    assert state["message"] == {"key": "kernel.event.missing", "params": {"event": "nope"}}
    assert runtime.store.records(DAY.id).all(Plan) == ()


def test_a_before_command_guard_blocks_a_compute_before_it_starts(runtime, monkeypatch):
    monkeypatch.setitem(sys.modules, GUARD.__name__, GUARD)
    guarded = replace(runtime, deployer=Layer(name="deployer", plugins=(*PLUGINS, "toy-guard")))
    client = serve(guarded)

    response = started(client, None, [CANCEL])

    assert response.status_code == 422
    assert response.json()["detail"]["reasons"] == [{"key": "toy-guard.device.other", "params": {}}]
    assert client.get("/api/notifications").json() == []
    assert runtime.store.records(DAY.id).get(Event, "ev2") is None


def added(runtime, base, order_id, at):
    runtime.store.apply(DAY.id, DISPATCHER, "toy-edit.order", [Put(Order(order_id, Point(55.80, 37.60)))], CLOCK)
    event = Event(id=f"add-{order_id}", at=at, kind="order-added", data={"order_id": order_id})
    request = day.PlanRequest(DAY.id, DISPATCHER, base.params, events=(event,), base_id=base.id)
    plan = day.commit(runtime, request, day.compute(runtime, request))
    day.select(runtime, DISPATCHER, plan.id)
    return plan


def test_an_order_added_by_an_earlier_event_and_already_departed_for_stays_once_in_the_plan(runtime, selected):
    first = added(runtime, selected, "o5", 530)

    plan = added(runtime, first, "o6", 700)

    assert "o5" in first.routes["e1"] + first.routes["e2"]
    assert max(Counter(order_id for route in plan.routes.values() for order_id in route).values()) == 1
