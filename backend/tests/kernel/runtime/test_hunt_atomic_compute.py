import os
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path

import pytest

from planner.kernel.changes import CommandCall, Committed
from planner.kernel.records import Plan
from planner.kernel.runtime import commands, day
from planner.kernel.runtime.store import open_store
from planner.kernel.settings import Layer
from tests.kernel.runtime import test_end_to_end as toys

runtime = toys.runtime

CRASH = '''
import os
import sys
import threading
from functools import cache
from pathlib import Path
from planner.kernel.changes import CommandCall
from planner.kernel.runtime import commands, loader
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime
from planner.kernel.settings import Layer
from tests.kernel.runtime import test_end_to_end as toys
for plugin in toys.TOYS:
    sys.modules[plugin.__name__] = plugin
root = Path(sys.argv[1])
deployer = Layer(name="deployer", plugins=toys.PLUGINS)
registry = cache(lambda plugins: loader.load(plugins, deployer, root / "data", root / "cache"))
store = open_store(root / "store", registry((*toys.PLUGINS, "toy-stamp")).record_types())
runtime = Runtime(store=store, registry=registry, deployer=deployer, clock=lambda: toys.CLOCK)
save = store.save
def crash():
    save()
    os._exit(73)
store.save = crash
call = CommandCall.model_validate_json(sys.argv[2])
runner = commands.operations(runtime)
runner.start(call, toys.DISPATCHER)
threading.Event().wait(10)
raise SystemExit("compute did not save")
'''


def test_a_crash_after_the_first_compute_save_keeps_the_whole_group_and_replay(runtime, tmp_path):
    original = CommandCall(name="kernel.compute", day_id=toys.DAY.id, request_id="atomic", args={"plugins": [*toys.PLUGINS, "toy-stamp"], "variants": [
        {"name": "Первый", "settings": {"kernel": {"seed": 1}}},
        {"name": "Второй", "settings": {"kernel": {"seed": 2}}},
    ]})
    runtime.store.save()
    runtime.store.close()
    env = {**os.environ, "PYTHONPATH": str(Path("backend").resolve())}
    child = subprocess.run([sys.executable, "-c", CRASH, str(tmp_path), original.model_dump_json()],
                           env=env, capture_output=True, text=True, timeout=20)
    assert child.returncode == 73, child.stderr
    runtime = replace(runtime, store=open_store(tmp_path / "store", runtime.registry((*toys.PLUGINS, "toy-stamp")).record_types()))
    try:
        plans = runtime.store.records(toys.DAY.id).all(Plan)
        assert len(plans) == 2
        assert len({plan.group_id for plan in plans}) == 1
        assert {plan.name for plan in plans} == {"Первый", "Второй"}
        replay = runtime.store.reply(original.request_id, toys.DISPATCHER)
        assert isinstance(replay, Committed)
        assert set(replay.result["plans"]) == {plan.id for plan in plans}
        assert all(runtime.store.cached(plan.id, plan.version) is not None for plan in plans)
        assert all(runtime.store.layer(plan.id) == (toys.Put(toys.Stamp("commit")),) for plan in plans)
        runner = commands.operations(runtime)
        retried = runner.start(original, toys.DISPATCHER)
        assert retried.state == "done"
        assert Committed.model_validate_json(retried.result) == replay
        assert runtime.store.records(toys.DAY.id).all(Plan) == plans
    finally:
        runtime.store.close()


def test_compute_callbacks_run_after_the_whole_group_and_reply_are_saved(runtime, monkeypatch):
    saved, notified = [], []
    save = runtime.store.save

    def tracked_save():
        save()
        saved.append((runtime.store.records(toys.DAY.id).all(Plan), runtime.store.reply("callback", toys.DISPATCHER)))

    def notified_plan(runtime, plan):
        notified.append((plan.id, saved[-1]))

    monkeypatch.setattr(runtime.store, "save", tracked_save)
    runtime = replace(runtime, on_plan_commit=notified_plan)
    runner = commands.operations(runtime)
    call = CommandCall(name="kernel.compute", day_id=toys.DAY.id, request_id="callback", args={"variants": [
        {"settings": {"kernel": {"seed": 1}}}, {"settings": {"kernel": {"seed": 2}}},
    ]})
    operation = runner.start(call, toys.DISPATCHER)
    deadline = time.monotonic() + 5
    while runner.get(operation.id).state == "running" and time.monotonic() < deadline:
        time.sleep(0.005)
    assert runner.get(operation.id).state == "done"
    assert len(notified) == 2
    assert all(len(plans) == 2 and isinstance(reply, Committed) for _, (plans, reply) in notified)
    assert len(saved) == 1


@pytest.mark.parametrize("count", [1, 2])
def test_direct_plan_commits_save_the_whole_group_before_callbacks(runtime, monkeypatch, count):
    saved, notified = [], []
    save = runtime.store.save

    def tracked_save():
        save()
        saved.append(runtime.store.records(toys.DAY.id).all(Plan))

    monkeypatch.setattr(runtime.store, "save", tracked_save)
    runtime = replace(runtime, on_plan_commit=lambda runtime, plan: notified.append((plan.id, saved[-1])))
    params = tuple(day.params_for(runtime, (Layer(name="plan", settings={"kernel": {"seed": seed}}),))
                   for seed in range(count))
    request = day.PlanRequest(day_id=toys.DAY.id, actor=toys.DISPATCHER, params=params[0])

    if count == 1:
        plans = (day.commit(runtime, request, day.compute(runtime, request)),)
    else:
        plans = day.variants(runtime, request, params)

    assert len(saved) == 1
    assert len(plans) == count and len(notified) == count
    assert all(len(persisted) == count for _, persisted in notified)
    assert {plan.id for plan in plans} == {plan_id for plan_id, _ in notified}
