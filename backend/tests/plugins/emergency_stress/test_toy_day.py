"""Стресс-проверка на игрушечном дне с настоящим ядром: оценка, потери, бюджет, версия плана и отмена правки."""

import sys
import time
from dataclasses import dataclass
from functools import cache

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from planner.kernel.changes import Actor, Put
from planner.kernel.records import ORDER_CANCELLED, Event, Plan
from planner.kernel.runtime import commands, day, http, loader
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime, RuntimeView
from planner.kernel.vocabulary import FEATURES, Supports
from planner.plugins.emergency_stress.report import Report

from tests.kernel.runtime.test_end_to_end import TOYS, module
from tests.plugins.emergency_dispatch.test_end_to_end import (
    BASE,
    CLOCK,
    DAY,
    DISPATCHER,
    ENGINEERS,
    ORDERS,
    OWN_TOYS,
    Seeded,
)

LIMITS = []


@dataclass(frozen=True)
class Recording:
    """Движок Seeded, который запоминает бюджет секунд каждого экземпляра."""

    def solve(self, instance, progress, view):
        LIMITS.append(instance.search.time_limit_s)
        return Seeded().solve(instance, progress, view)


RECORDING = module(
    "toy-recording",
    lambda api: api.add("engine", Recording()),
    provides=("engine",),
    requires=("instance",),
    supports=Supports(features=FEATURES),
)
EDIT = next(plugin for plugin in TOYS if plugin.__name__.endswith("toy_edit"))
PLUGINS = (*BASE, "toy-recording", "toy-edit", "emergency-dispatch", "emergency-stress")


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    for plugin in (*TOYS, *OWN_TOYS, RECORDING):
        monkeypatch.setitem(sys.modules, plugin.__name__, plugin)
    deployer = loader.deployer_layer().model_copy(update={"plugins": PLUGINS})
    registry = cache(lambda chosen: loader.load(chosen, deployer, tmp_path / "data", tmp_path / "cache"))
    store = open_store(tmp_path / "store", registry(PLUGINS).record_types())
    store.apply(DAY.id, DISPATCHER, "kernel.import", [Put(DAY), *map(Put, ENGINEERS), *map(Put, ORDERS)], CLOCK)
    return Runtime(store=store, registry=registry, deployer=deployer, clock=lambda: CLOCK)


@pytest.fixture
def selected(runtime):
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=day.params_for(runtime, ()))
    plan = day.commit(runtime, request, day.compute(runtime, request))
    day.select(runtime, DISPATCHER, plan.id)
    return runtime.store.records(DAY.id).get(Plan, plan.id)


@pytest.fixture
def client(runtime):
    app = FastAPI()
    app.include_router(http.router(runtime, commands.operations(runtime)))
    return TestClient(app, headers={"X-Session": DISPATCHER.id})


def run(client, plan, **args):
    body = {
        "name": "emergency-stress.run",
        "day_id": DAY.id,
        "plan_id": plan.id,
        "expected_version": plan.version,
        "request_id": f"stress-{plan.version}",
        "args": {"addresses": 2, "moments": [600, 700], "budget_s": 2, **args},
    }
    state = client.post("/api/operations/emergency-stress.run", json=body).json()
    deadline = time.monotonic() + 20
    while state["state"] == "running" and time.monotonic() < deadline:
        time.sleep(0.01)
        state = client.get(f"/api/operations/{state['id']}").json()
    return state


def stored(runtime, kind, id):
    return runtime.store.records(DAY.id).get(kind, id)


def test_reactions_come_from_the_evaluation_and_done_or_cancelled_orders_are_not_lost(runtime, selected, client, monkeypatch):
    budgets = []
    replan = RuntimeView.replan

    def recorded_replan(self, *args, **kwargs):
        budgets.append(kwargs["time_limit_s"])
        return replan(self, *args, **kwargs)

    monkeypatch.setattr(RuntimeView, "replan", recorded_replan)
    cancel = Event(id="cancel-o8", at=590, kind=ORDER_CANCELLED, data={"order_id": "o8"})
    runtime.store.apply(DAY.id, DISPATCHER, "toy.event", [Put(cancel)], CLOCK)
    LIMITS.clear()

    state = run(client, selected)

    report = stored(runtime, Report, selected.id)
    assert state["state"] == "done", state["message"]
    assert {(cell.moment, cell.lost, cell.failure) for cell in report.cells} == {(600, 0, None), (700, 0, None)}
    assert all(cell.reaction is not None and cell.reaction >= 0 for cell in report.cells)
    assert all(not order_id.startswith("SOS") for route in selected.routes.values() for order_id in route)
    assert budgets and set(budgets) == {2}
    assert LIMITS and set(LIMITS) == {1}


def test_the_run_keeps_the_plan_version_and_undo_still_reverts_the_manual_edit(runtime, selected, client):
    edit = {"order": "o1", "to": "e2"}
    moved = client.post(
        "/api/commands",
        json={
            "name": "toy-edit.move",
            "plan_id": selected.id,
            "expected_version": selected.version,
            "request_id": "move-o1",
            "args": edit,
        },
    )
    edited = stored(runtime, Plan, selected.id)

    state = run(client, edited)

    after_run = stored(runtime, Plan, selected.id)
    entry = runtime.store.journal(DAY.id)[-1]
    undo = {"name": "kernel.undo", "plan_id": selected.id, "expected_version": after_run.version, "request_id": "u1"}
    undone = client.post("/api/commands", json=undo)
    reverted = stored(runtime, Plan, selected.id)
    assert moved.status_code == 200 and state["state"] == "done", state["message"]
    assert after_run.version == edited.version
    assert (entry.action, entry.actor) == ("emergency-stress.run", Actor("plugin", "emergency-stress"))
    assert undone.status_code == 200, undone.text
    assert reverted.routes == selected.routes
    assert stored(runtime, Report, selected.id).version == edited.version
