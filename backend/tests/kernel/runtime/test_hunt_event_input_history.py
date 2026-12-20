import sys
import threading
import time
from dataclasses import replace

from planner.kernel.changes import CommandCall, Committed, Entry, Put
from planner.kernel.evaluation import Explanation
from planner.kernel.messages import message
from planner.kernel.records import Event, Plan, Point, PositionFact
from planner.kernel.runtime import commands, day
from planner.kernel.runtime.read import answer
from planner.kernel.settings import Layer
from tests.kernel.runtime import test_end_to_end as toys

runtime = toys.runtime
EVENT = Event("cancel", 600, "order-cancelled", {"order_id": "o1"})


def test_staged_event_commit_keeps_the_position_used_before_a_backdated_gps_arrival(runtime, monkeypatch):
    def explain(evaluation, view):
        point = view.day.engineers["e2"].position or toys.DEPOT
        return (Explanation(message("toy-position", "start", lat=point.lat, lon=point.lon), engineer_id="e2"),)

    plugin = toys.module("toy-position", lambda api: api.add("explanations", explain))
    monkeypatch.setitem(sys.modules, plugin.__name__, plugin)
    runtime = replace(runtime, deployer=Layer(name="deployer", plugins=(*toys.PLUGINS, "toy-position")))
    request = day.PlanRequest(toys.DAY.id, toys.DISPATCHER, day.params_for(runtime, ()))
    base = day.commit(runtime, request, day.compute(runtime, request))
    day.select(runtime, toys.DISPATCHER, base.id)
    calculated, release = threading.Event(), threading.Event()
    original, outcomes = commands.variant_outcomes, []

    def paused(*args, **kwargs):
        result = original(*args, **kwargs)
        outcomes.extend(result)
        calculated.set()
        assert release.wait(5)
        return result

    monkeypatch.setattr(commands, "variant_outcomes", paused)
    runner = commands.operations(runtime)
    call = CommandCall(name="kernel.compute", day_id=toys.DAY.id, plan_id=base.id,
                       expected_version=base.version, request_id="event-history", at=600,
                       args={"events": [EVENT], "variants": [
                           {"settings": {"kernel": {"seed": 1}}},
                           {"settings": {"kernel": {"seed": 2}}},
                       ]})
    operation = runner.start(call, toys.DISPATCHER)
    try:
        assert calculated.wait(5)
        with day.QUEUE, runtime.store.transaction():
            runtime.store.apply(toys.DAY.id, toys.DISPATCHER, "gps", (
                Put(PositionFact("e2", 599 * 60, Point(55.90, 37.60))),
            ), toys.CLOCK)
            runtime.store.save()
    finally:
        release.set()
    deadline = time.monotonic() + 5
    while runner.get(operation.id).state == "running" and time.monotonic() < deadline:
        time.sleep(0.005)
    ended = runner.get(operation.id)
    assert ended.state == "done"
    committed = Committed.model_validate_json(ended.result)
    plans = tuple(runtime.store.records(toys.DAY.id).get(Plan, plan_id) for plan_id in committed.result["plans"])
    for plan, (_, outcome) in zip(plans, outcomes, strict=True):
        args = {"day_id": toys.DAY.id, "plan_id": plan.id}
        found = answer(runtime, toys.DISPATCHER, "kernel.plan", args)
        assert next(engineer.start for engineer in found.engineers if engineer.id == "e2") == toys.DEPOT
        assert found.routes == outcome.evaluation.routes
        assert plan.basis == outcome.plan.basis
        assert Put(EVENT) in runtime.store.layer(plan.id)
        assert answer(runtime, toys.DISPATCHER, "kernel.card", {**args, "engineer_id": "e2"}).explanations == (
            Explanation(message("toy-position", "start", lat=toys.DEPOT.lat, lon=toys.DEPOT.lon), engineer_id="e2"),
        )
        assert day._scheduled(runtime, plan) == outcome.evaluation
    assert isinstance(day.select(runtime, toys.DISPATCHER, plans[0].id), Entry)
    assert day.selection_conflict(runtime, plans[1]) is None
    for plan, (_, outcome) in zip(plans, outcomes, strict=True):
        assert day._scheduled(runtime, plan) == outcome.evaluation
        found = answer(runtime, toys.DISPATCHER, "kernel.plan", {"day_id": toys.DAY.id, "plan_id": plan.id})
        assert next(engineer.start for engineer in found.engineers if engineer.id == "e2") == toys.DEPOT
    assert runtime.store.records(toys.DAY.id).get(Event, EVENT.id) == EVENT
    assert commands.operations(runtime).start(call, toys.DISPATCHER).result == ended.result
    runtime.store.apply(toys.DAY.id, toys.DISPATCHER, "kernel.event", (
        Put(Event("another", 600, "order-cancelled", {"order_id": "o2"})),
    ), toys.CLOCK)
    assert day.selection_conflict(runtime, plans[1]) is not None


def test_selecting_a_descendant_does_not_stale_another_child_that_inherited_its_event(runtime):
    request = day.PlanRequest(toys.DAY.id, toys.DISPATCHER, day.params_for(runtime, ()), events=(EVENT,), at_s=600 * 60)
    parent = day.commit(runtime, request, day.compute(runtime, request))
    request = replace(request, base_id=parent.id, events=())
    children = tuple(day.commit(runtime, request, day.compute(runtime, request)) for _ in range(2))
    assert children[0].events == children[1].events == ()

    assert isinstance(day.select(runtime, toys.DISPATCHER, children[0].id), Entry)

    assert day.selection_conflict(runtime, children[1]) is None
    assert isinstance(day.select(runtime, toys.DISPATCHER, children[1].id), Entry)
    assert runtime.store.records(toys.DAY.id).get(Event, EVENT.id) == EVENT


def test_two_calculations_can_commit_the_identical_event_without_advancing_their_input_basis(runtime):
    request = day.PlanRequest(toys.DAY.id, toys.DISPATCHER, day.params_for(runtime, ()), events=(EVENT,), at_s=600 * 60)
    outcomes = tuple(day.compute(runtime, request) for _ in range(2))

    plans = tuple(day.commit(runtime, request, outcome) for outcome in outcomes)

    assert all(isinstance(plan, Plan) for plan in plans)
    assert all(plan.basis == outcome.plan.basis for plan, outcome in zip(plans, outcomes, strict=True))
    assert all(day.selection_conflict(runtime, plan) is None for plan in plans)
    assert runtime.store.records(toys.DAY.id).get(Event, EVENT.id) == EVENT
