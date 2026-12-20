import json
import os
from dataclasses import replace

import pytest

from planner.kernel.changes import CommandCall, Committed, Put
from planner.kernel.records import Event, Order, Plan
from planner.kernel.runtime import commands, day
from planner.kernel.runtime.read import answer
from planner.kernel.vocabulary import Supports
from tests.kernel.runtime.test_compute_operation import computed, serve
from tests.plugins.stability.kernel import CLOCK, DAY, DISPATCHER, TOYS, make_runtime, planned


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    engine = next(toy for toy in TOYS if toy.MANIFEST.id == "toy-engine")
    monkeypatch.setattr(engine, "MANIFEST", engine.MANIFEST.model_copy(update={"supports": Supports(features=engine.MANIFEST.supports.features | {"allowed"})}))
    return make_runtime(tmp_path, monkeypatch, ("stability", "manual-edit"))


def manually_moved(runtime):
    _, base = planned(runtime)
    base = replace(base, name="Маршрут диспетчера")
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.rename", (Put(base),), CLOCK)
    call = CommandCall(name="manual-edit.move", plan_id=base.id, expected_version=base.version, request_id="move", at=0, args={"order_id": "o4", "engineer_id": "e2", "position": 0})
    assert isinstance(commands.execute(runtime, call, DISPATCHER), Committed)
    return runtime.store.records(DAY.id).get(Plan, base.id)


@pytest.mark.parametrize("mode", ("minimal", "balanced", "free"))
def test_recompute_creates_a_named_child_using_the_source_params_and_mode(runtime, mode):
    base = manually_moved(runtime)
    client = serve(runtime)

    state = computed(client, plan_id=base.id, expected_version=base.version, args={"recompute_mode": mode})

    assert state["state"] == "done", state
    result = json.loads(state["result"])
    child = runtime.store.records(DAY.id).get(Plan, result["plan_id"])
    assert result["result"]["plans"] == [child.id]
    assert child.id != base.id and child.parent_id == base.id
    assert child.name == base.name + ", пересчёт" and child.origin == "recompute"
    assert runtime.store.records(DAY.id).get(Plan, base.id) == base
    assert child.params.plugins == base.params.plugins
    assert child.params.settings["manual-edit"] == base.params.settings["manual-edit"]
    assert child.params.settings["kernel"]["from_scratch"] is (mode == "free")
    expected_price = 300_000 if mode == "minimal" else base.params.settings["stability"]["price_m"]
    assert child.params.settings["stability"]["price_m"] == expected_price
    row = next(row for row in answer(runtime, DISPATCHER, "kernel.tree", {}).folders[0].days[0].plans if row.plan.id == child.id)
    assert row.edited is (mode != "free")
    if mode == "free":
        assert "o4" in child.routes["e1"]
    else:
        assert child.routes == base.routes


def test_recomputed_manual_source_stays_edited_and_is_only_marked_after_success(runtime):
    base = manually_moved(runtime)
    changed = Event(id="changed", kind="order-added", at=480, data={"order_id": "o5"})
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.event", (Put(changed),), CLOCK)
    client = serve(runtime)
    rows = answer(runtime, DISPATCHER, "kernel.tree", {}).folders[0].days[0].plans
    source = next(row for row in rows if row.plan.id == base.id)
    assert source.stale and source.edited and not source.recomputed

    state = computed(client, plan_id=base.id, expected_version=base.version, args={"recompute_mode": "minimal"})

    assert state["state"] == "done", state
    rows = answer(runtime, DISPATCHER, "kernel.tree", {}).folders[0].days[0].plans
    source = next(row for row in rows if row.plan.id == base.id)
    child = next(row for row in rows if row.plan.parent_id == base.id)
    assert source.stale and source.edited and source.recomputed
    assert not child.stale and child.edited and not child.recomputed
    call = CommandCall(name="manual-edit.move", plan_id=child.plan.id, expected_version=child.plan.version, request_id="move-child", at=0, args={"order_id": "o3", "engineer_id": "e2", "position": 0})
    assert isinstance(commands.execute(runtime, call, DISPATCHER), Committed)
    rows = answer(runtime, DISPATCHER, "kernel.tree", {}).folders[0].days[0].plans
    assert next(row for row in rows if row.plan.id == base.id).recomputed


def test_recompute_retains_the_source_draft_layer(runtime):
    base = manually_moved(runtime)
    order = runtime.store.records(DAY.id).get(Order, "o3")
    runtime.store.set_layer(base.id, (Put(replace(order, point=replace(order.point, address="Новое место"))),))
    client = serve(runtime)

    state = computed(client, plan_id=base.id, expected_version=base.version, args={"recompute_mode": "minimal"})

    assert state["state"] == "done", state
    child_id = json.loads(state["result"])["plan_id"]
    assert runtime.store.records(DAY.id, child_id).get(Order, "o3").point.address == "Новое место"
    assert runtime.store.records(DAY.id).get(Order, "o3").point.address != "Новое место"


def test_invalid_recompute_mode_is_rejected_before_starting(runtime):
    client = serve(runtime)
    response = client.post("/api/operations/kernel.compute", json={"name": "kernel.compute", "day_id": DAY.id, "request_id": "bad", "args": {"recompute_mode": "unknown"}})

    assert response.status_code == 422
    assert response.json()["detail"]["params"]["fields"] == ["args.recompute_mode"]
    assert runtime.store.records(DAY.id).all(Plan) == ()


@pytest.mark.parametrize("engine", ("engine-ortools", pytest.param("engine-external", marks=pytest.mark.skipif(not os.path.isfile(os.environ.get("PLANNER_VRP_BIN", "")), reason="External solver is not built"))))
def test_minimal_recompute_keeps_manual_removals_and_allows_explicit_restoration(tmp_path, monkeypatch, engine):
    runtime = make_runtime(tmp_path, monkeypatch, ("stability", "manual-edit"), engine=engine)
    _, base = planned(runtime, settings={"kernel": {"time_limit_s": 1, "no_improve_s": 1}})
    call = CommandCall(name="manual-edit.unassign", plan_id=base.id, expected_version=base.version, request_id="unassign", at=0, args={"order_id": "o4"})
    assert isinstance(commands.execute(runtime, call, DISPATCHER), Committed)
    source = runtime.store.records(DAY.id).get(Plan, base.id)
    assert all("o4" not in orders for orders in source.routes.values())
    client = serve(runtime)

    for index in range(2):
        state = computed(client, request_id=f"minimal-{index}", plan_id=source.id, expected_version=source.version, args={"recompute_mode": "minimal"})
        assert state["state"] == "done", state
        source = runtime.store.records(DAY.id).get(Plan, json.loads(state["result"])["plan_id"])
        assert all("o4" not in orders for orders in source.routes.values())
        assert "o4" in day.schedule(runtime, runtime.store.records(DAY.id), source).unassigned
    assert runtime.store.records(DAY.id).get(Order, "o4") is not None

    state = computed(client, request_id="free", plan_id=source.id, expected_version=source.version, args={"recompute_mode": "free"})
    assert state["state"] == "done", state
    free = runtime.store.records(DAY.id).get(Plan, json.loads(state["result"])["plan_id"])
    assert any("o4" in orders for orders in free.routes.values())

    call = CommandCall(name="manual-edit.move", plan_id=source.id, expected_version=source.version, request_id="restore", at=0, args={"order_id": "o4", "engineer_id": "e2"})
    assert isinstance(commands.execute(runtime, call, DISPATCHER), Committed)
    restored = runtime.store.records(DAY.id).get(Plan, source.id)
    assert "o4" in restored.routes["e2"]
    assert "o4" not in restored.params.settings["manual-edit"]["removed"]
