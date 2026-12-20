import threading

import pytest

from planner.kernel.changes import CommandCall, Put
from planner.kernel.editor import Operation
from planner.kernel.records import Engineer
from planner.kernel.runtime import commands
from tests.kernel.runtime.world import DAY, DISPATCHER


@pytest.mark.parametrize("step", ["command", "import"])
def test_cancellation_while_waiting_for_commit_lock_writes_nothing(world, monkeypatch, step):
    waiting, release = threading.Event(), threading.Event()

    class HeldQueue:
        def __enter__(self):
            waiting.set()
            assert release.wait(5)

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(commands, "_QUEUE", HeldQueue())
    runner = commands.operations(world.runtime)
    operation = Operation(id="blocked", kind="edit.import", actor=DISPATCHER)
    runner.states[operation.id] = operation
    runner.cancels[operation.id] = threading.Event()
    call = CommandCall(name=operation.kind, day_id=DAY.id, request_id="blocked")
    ended = []
    thread = threading.Thread(target=lambda: ended.append(runner._end(
        operation, call, ("edit", [Put(Engineer(id="new", name="Новый", mode="car"))]), step
    )))
    thread.start()
    try:
        assert waiting.wait(5)
        runner.cancel(operation.id)
    finally:
        release.set()
        thread.join(5)
    assert not thread.is_alive()
    assert ended[0].state == "cancelled"
    assert world.store.journal(DAY.id) == ()
    assert world.store.records(DAY.id).get(Engineer, "new") is None
    assert world.store.reply(call.request_id, DISPATCHER) is None
