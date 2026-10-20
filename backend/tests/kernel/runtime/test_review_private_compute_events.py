import threading

from planner.kernel.changes import Block, Put
from planner.kernel.messages import message
from planner.kernel.records import Event, Order
from planner.kernel.runtime import day
from planner.kernel.runtime.store import open_store
from tests.kernel.runtime.test_compute_events import CANCEL, computed_plan, finished, serve, started
from tests.kernel.runtime.test_end_to_end import CLOCK, DAY, DISPATCHER, runtime, selected


def test_cancelled_calculation_keeps_an_identical_event_committed_by_another_calculation(runtime, selected, monkeypatch):
    entered = threading.Event()
    release = threading.Event()
    original = day.run_strategy
    first = True

    def held(view, attempt):
        nonlocal first
        if not first:
            return original(view, attempt)
        first = False
        entered.set()
        assert release.wait(5)
        return Block(message("kernel", "cancelled"))

    monkeypatch.setattr(day, "run_strategy", held)
    client = serve(runtime)
    pending = started(client, selected, [CANCEL], "pending")
    try:
        assert entered.wait(5)
        exposed = runtime.store.records(DAY.id).get(Event, CANCEL["id"])
        completed = finished(client, started(client, selected, [CANCEL], "completed"))
        assert completed["state"] == "done"
        plan = computed_plan(runtime, completed)
        client.post(f"/api/operations/{pending.json()['id']}/cancel")
    finally:
        release.set()
    assert finished(client, pending)["state"] == "cancelled"
    assert runtime.store.records(DAY.id).get(Event, CANCEL["id"]) == Event(**CANCEL)
    assert plan.events == (CANCEL["id"],)
    assert exposed is None


def test_unrelated_save_does_not_persist_events_from_an_unfinished_direct_calculation(runtime, selected, monkeypatch):
    entered = threading.Event()
    release = threading.Event()
    answers = []

    def interrupted(view, attempt):
        entered.set()
        assert release.wait(5)
        return Block(message("kernel", "cancelled"))

    monkeypatch.setattr(day, "run_strategy", interrupted)
    request = day.PlanRequest(DAY.id, DISPATCHER, selected.params, events=(Event(**CANCEL),), base_id=selected.id)

    worker = threading.Thread(target=lambda: answers.append(day.compute(runtime, request)))
    worker.start()
    try:
        assert entered.wait(5)
        runtime.store.apply(DAY.id, DISPATCHER, "unrelated", (Put(Order("other", None)),), CLOCK)
        runtime.store.save()
        root = runtime.store._root
        runtime.store.close()
        reopened = open_store(root, ())
        try:
            assert reopened.records(DAY.id).get(Order, "other") == Order("other", None)
            assert reopened.records(DAY.id).get(Event, CANCEL["id"]) is None
        finally:
            reopened.close()
    finally:
        release.set()
        worker.join(5)
    assert len(answers) == 1 and isinstance(answers[0], Block)
