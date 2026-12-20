import threading
import time

from planner.kernel.changes import CommandCall, Committed
from planner.kernel.records import Plan
from planner.kernel.runtime import commands, day
from tests.kernel.runtime import test_end_to_end as toys

runtime = toys.runtime


def test_compute_cannot_commit_after_its_parent_is_deleted(runtime, monkeypatch):
    request = day.PlanRequest(day_id=toys.DAY.id, actor=toys.DISPATCHER, params=day.params_for(runtime, ()))
    parent = day.commit(runtime, request, day.compute(runtime, request))
    calculated, release = threading.Event(), threading.Event()
    variant_outcomes = commands.variant_outcomes

    def paused(*args, **kwargs):
        outcomes = variant_outcomes(*args, **kwargs)
        calculated.set()
        assert release.wait(5)
        return outcomes

    monkeypatch.setattr(commands, "variant_outcomes", paused)
    runner = commands.operations(runtime)
    call = CommandCall(name="kernel.compute", day_id=toys.DAY.id, plan_id=parent.id,
                       expected_version=parent.version, request_id="recompute")
    operation = runner.start(call, toys.DISPATCHER)
    try:
        assert calculated.wait(5)
        deletion = CommandCall(name="kernel.delete", day_id=toys.DAY.id, plan_id=parent.id,
                               expected_version=parent.version, request_id="delete")
        assert isinstance(commands.execute(runtime, deletion, toys.DISPATCHER), Committed)
    finally:
        release.set()
    deadline = time.monotonic() + 5
    while runner.get(operation.id).state == "running" and time.monotonic() < deadline:
        time.sleep(0.005)
    ended = runner.get(operation.id)
    assert ended.state == "failed"
    assert ended.message.key == "kernel.plan.missing"
    assert runtime.store.records(toys.DAY.id).all(Plan) == ()
