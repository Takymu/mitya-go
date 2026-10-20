import sys
import time
from dataclasses import replace

import pytest

from planner.kernel.changes import Actor, CommandCall, Committed, Put, Reply
from planner.kernel.records import Plan, PositionFact
from planner.kernel.runtime import commands, day
from planner.kernel.runtime.store import open_store
from planner.kernel.settings import Layer
from tests.kernel.runtime import test_end_to_end as toys

runtime = toys.runtime


def finished(runner, operation):
    deadline = time.monotonic() + 5
    while runner.get(operation.id).state == "running" and time.monotonic() < deadline:
        time.sleep(0.005)
    ended = runner.get(operation.id)
    assert ended.state == "done"
    return Committed.model_validate_json(ended.result)


@pytest.fixture(params=[False, True], ids=["empty", "changes"])
def reporting(runtime, monkeypatch, request):
    calls = []

    def run(args, view):
        calls.append((view.actor, view.plan.id))
        changes = (Put(PositionFact("e1", 30000 + len(calls), toys.DEPOT)),) if request.param else ()
        return Reply(changes=changes, result={"plan": view.plan.id, "actor": view.actor.id})

    plugin = toys.module("toy-report", lambda api: api.add("operations", run, key="run"))
    monkeypatch.setitem(sys.modules, plugin.__name__, plugin)
    runtime = replace(runtime, deployer=Layer(name="deployer", plugins=(*toys.PLUGINS, "toy-report")))
    plan_request = day.PlanRequest(day_id=toys.DAY.id, actor=toys.DISPATCHER, params=day.params_for(runtime, ()))
    plans = tuple(day.commit(runtime, plan_request, day.compute(runtime, plan_request)) for _ in range(2))
    return runtime, plans, calls


def call(plan):
    return CommandCall(name="toy-report.run", plan_id=plan.id, expected_version=plan.version,
                       request_id="report", args={"same": True})


def test_planless_operations_do_not_share_the_plugins_replay_identity(reporting):
    runtime, plans, calls = reporting
    runner = commands.operations(runtime)
    other = Actor("session", "other")

    first = finished(runner, runner.start(call(plans[0]), toys.DISPATCHER))
    second = finished(runner, runner.start(call(plans[1]), other))

    assert first.result == {"plan": plans[0].id, "actor": toys.DISPATCHER.id}
    assert second.result == {"plan": plans[1].id, "actor": other.id}
    assert first.plan_id is None and second.plan_id is None
    assert calls == [(toys.DISPATCHER, plans[0].id), (other, plans[1].id)]
    assert all(runtime.store.records(toys.DAY.id).get(Plan, plan.id) == plan for plan in plans)
    assert all(entry.actor == Actor("plugin", "toy-report") for entry in runtime.store.journal(toys.DAY.id)
               if entry.action == "toy-report.run")


def test_planless_operation_replays_the_original_call_after_store_restart(reporting, tmp_path):
    runtime, plans, calls = reporting
    runner = commands.operations(runtime)
    original = call(plans[0])
    first = finished(runner, runner.start(original, toys.DISPATCHER))
    runtime.store.close()
    runtime = replace(runtime, store=open_store(tmp_path / "store", runtime.registry(runtime.deployer.plugins).record_types()))
    try:
        runner = commands.operations(runtime)
        again = finished(runner, runner.start(original, toys.DISPATCHER))

        assert again == first
        assert calls == [(toys.DISPATCHER, plans[0].id)]
        reused = runner.start(call(plans[1]), toys.DISPATCHER)
        assert isinstance(reused, commands.Rejected)
        assert reused.reasons[0].key == "kernel.request.reused"
    finally:
        runtime.store.close()
