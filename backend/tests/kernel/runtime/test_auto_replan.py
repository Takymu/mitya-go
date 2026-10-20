import threading
import time
from dataclasses import replace

import pytest

from planner.kernel.changes import CommandCall, Put
from planner.kernel.messages import message
from planner.kernel.records import Plan, StatusFact
from planner.kernel.runtime import commands, drift
from planner.kernel.runtime.commands import tick
from planner.kernel.runtime.day import KERNEL_ACTOR
from planner.kernel.runtime.read import answer
from tests.kernel.runtime import test_end_to_end as toys
from tests.kernel.runtime.test_compute_operation import serve
from tests.kernel.runtime.test_end_to_end import CLOCK, DAY, DISPATCHER, runtime, selected

E2_ON_TIME = StatusFact("e2", "o2", "started", 545 * 60)


def at(runtime, minute):
    return replace(runtime, clock=lambda: f"2026-10-19T{minute // 60:02d}:{minute % 60:02d}:00+03:00")


def record(runtime, *items):
    runtime.store.apply(DAY.id, DISPATCHER, "toy-edit.mark", [Put(item) for item in items], CLOCK)


def started(engineer, order, minute):
    return StatusFact(engineer, order, "started", minute * 60)


def drafts(runtime):
    return [plan for plan in runtime.store.records(DAY.id).all(Plan) if plan.origin == "drift"]


def automatic(runner):
    return [operation for operation in runner.states.values() if operation.actor == KERNEL_ACTOR]


def wait_for_drafts(runtime, count=1, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and len(drafts(runtime)) < count:
        time.sleep(0.005)
    return drafts(runtime)


def settle(runner, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and any(item.state == "running" for item in runner.states.values()):
        time.sleep(0.005)
    return list(runner.states.values())


def late_by_20(runtime):
    later = at(runtime, 563)
    record(later, started("e1", "o1", 563), E2_ON_TIME)
    return later


@pytest.fixture
def held(selected, monkeypatch):
    release = threading.Event()
    solve = toys.Greedy.solve

    def slow(self, instance, progress, view):
        release.wait(5)
        return solve(self, instance, progress, view)

    monkeypatch.setattr(toys.Greedy, "solve", slow)
    yield release
    release.set()


def test_a_delay_of_20_min_starts_one_draft_and_exposes_it_on_the_day(runtime, selected):
    later = late_by_20(runtime)
    runner = commands.operations(later)

    tick(later, {}, runner)
    found = wait_for_drafts(later)

    assert len(found) == 1
    draft = found[0]
    assert (draft.origin, draft.parent_id, draft.status) == ("drift", selected.id, "draft")
    assert draft.name == "Пересчёт 09:23"
    assert draft.notes[-1] == message("kernel", "drift.behind", engineer="e1", minutes=20)
    view = answer(later, DISPATCHER, "kernel.day", {"day_id": DAY.id})
    assert view.drift.plan.id == draft.id and view.drift.reason == draft.notes[-1]
    assert toys.stored(later, selected.id).status == "selected"


def test_a_delay_of_10_min_starts_no_draft(runtime, selected):
    later = at(runtime, 553)
    runner = commands.operations(later)
    record(later, started("e1", "o1", 553), E2_ON_TIME)

    tick(later, {}, runner)

    assert runner.states == {}


def test_20_min_ahead_of_the_plan_starts_one_draft(runtime, selected):
    later = at(runtime, 523)
    runner = commands.operations(later)
    record(later, started("e1", "o1", 523))

    tick(later, {}, runner)
    found = wait_for_drafts(later)

    assert len(found) == 1
    assert found[0].notes[-1] == message("kernel", "drift.ahead", engineer="e1", minutes=20)


def test_a_stale_note_on_the_selected_plan_starts_one_draft(runtime, selected):
    later = at(runtime, 540)
    runner = commands.operations(later)
    note = message("duration-variable", "stale", order="o1")
    stored = toys.stored(later, selected.id)
    marked = replace(stored, version=stored.version + 1, notes=(*stored.notes, note))
    record(later, marked)

    tick(later, {}, runner)
    found = wait_for_drafts(later)

    assert len(found) == 1
    assert found[0].notes[-1] == message("kernel", "drift.house-changed")


def test_a_pending_automatic_draft_blocks_a_new_automatic_compute(runtime, selected):
    later = late_by_20(runtime)
    first = commands.operations(later)
    tick(later, {}, first)
    wait_for_drafts(later)
    settle(first)

    fresh = commands.operations(at(later, 568))
    tick(at(later, 568), {}, fresh)

    assert fresh.states == {}


def test_the_deployer_threshold_controls_the_trigger(runtime, selected):
    deployer = runtime.deployer.model_copy(
        update={"settings": {**runtime.deployer.settings, "kernel": {"drift_min": 25}}}
    )
    later = replace(late_by_20(runtime), deployer=deployer)
    runner = commands.operations(later)

    tick(later, {}, runner)

    assert runner.states == {}


def test_a_day_without_a_selected_plan_is_ignored(runtime, selected):
    later = late_by_20(runtime)
    runner = commands.operations(later)
    record(later, replace(selected, status="draft"))

    tick(later, {}, runner)

    assert runner.states == {}


def test_a_tick_and_a_dispatcher_compute_at_once_both_finish(runtime, selected, monkeypatch):
    later = late_by_20(runtime)
    runner = commands.operations(later)
    detecting = threading.Event()
    detect = drift.detect

    def slow(*args):
        detecting.set()
        time.sleep(0.2)
        return detect(*args)

    monkeypatch.setattr(drift, "detect", slow)
    ticking = threading.Thread(target=tick, args=(later, {}, runner), daemon=True)
    ticking.start()
    detecting.wait(5)
    call = CommandCall(name="kernel.compute", day_id=DAY.id, request_id="c1")
    computing = threading.Thread(target=runner.start, args=(call, DISPATCHER), daemon=True)
    computing.start()
    ticking.join(5)
    computing.join(5)

    assert not ticking.is_alive() and not computing.is_alive()
    settle(runner)


def test_a_failing_automatic_step_still_returns_the_new_facts_cursor(runtime, selected, monkeypatch):
    later = at(late_by_20(runtime), 564)

    def broken(*args):
        raise RuntimeError("drift")

    monkeypatch.setattr(drift, "detect", broken)

    assert tick(later, {}, commands.operations(later)) == {DAY.id: 564 * 60}


def test_an_automatic_draft_made_stale_by_a_later_fact_stops_blocking_and_leaves_the_day(runtime, selected):
    later = late_by_20(runtime)
    first = commands.operations(later)
    tick(later, {}, first)
    wait_for_drafts(later)
    settle(first)

    record(later, StatusFact("e2", "o2", "arrived", 545 * 60))

    assert answer(later, DISPATCHER, "kernel.day", {"day_id": DAY.id}).drift is None
    fresh = commands.operations(at(later, 568))
    tick(at(later, 568), {}, fresh)
    assert len(automatic(fresh)) == 1
    settle(fresh)


def test_an_on_time_start_two_hours_past_the_planned_finish_starts_one_draft(runtime, selected):
    later = at(runtime, 693)
    record(later, started("e1", "o1", 543), StatusFact("e2", "o4", "finished", 610 * 60))
    runner = commands.operations(later)

    tick(later, {}, runner)
    found = wait_for_drafts(later)

    assert found[0].notes[-1] == message("kernel", "drift.behind", engineer="e1", minutes=120)


def test_an_engineer_without_facts_who_has_not_left_by_17_starts_one_draft(runtime, selected):
    later = at(runtime, 17 * 60)
    runner = commands.operations(later)

    tick(later, {}, runner)
    found = wait_for_drafts(later)

    assert found[0].notes[-1] == message("kernel", "drift.behind", engineer="e1", minutes=480)


def test_a_client_cannot_mark_its_compute_as_automatic(runtime, selected):
    client = serve(runtime)
    reason = message("kernel", "drift.behind", engineer="e1", minutes=20).model_dump(mode="json")
    args = {"origin": "drift", "note": reason}
    body = {"name": "kernel.compute", "day_id": DAY.id, "request_id": "c1", "args": args}

    response = client.post("/api/operations/kernel.compute", json=body)

    assert response.status_code == 422
    assert response.json()["detail"]["key"] == "kernel.request.invalid"


def test_a_running_dispatcher_compute_keeps_the_automatic_compute_from_starting(runtime, held):
    later = late_by_20(runtime)
    runner = commands.operations(later)
    dispatcher = runner.start(CommandCall(name="kernel.compute", day_id=DAY.id, request_id="c1"), DISPATCHER)

    tick(later, {}, runner)

    assert dispatcher.state == "running" and automatic(runner) == []
    held.set()
    settle(runner)


def test_a_running_automatic_compute_keeps_a_second_one_from_starting(runtime, held):
    deployer = runtime.deployer.model_copy(update={"settings": {"kernel": {"drift_cooldown_min": 0}}})
    later = replace(late_by_20(runtime), deployer=deployer)
    runner = commands.operations(later)
    tick(later, {}, runner)

    tick(at(later, 564), {}, runner)

    assert [operation.state for operation in automatic(runner)] == ["running"]
    held.set()
    settle(runner)


def test_the_cooldown_holds_a_fresh_drift_after_an_unanswered_draft_until_it_ends(runtime, selected):
    later = late_by_20(runtime)
    runner = commands.operations(later)
    tick(later, {}, runner)
    wait_for_drafts(later)
    settle(runner)
    record(later, StatusFact("e2", "o2", "arrived", 545 * 60))

    tick(at(later, 568), {}, runner)
    held_back = len(automatic(runner))
    tick(at(later, 574), {}, runner)

    assert (held_back, len(automatic(runner))) == (1, 2)
    settle(runner)


def test_a_failed_automatic_compute_stays_out_of_the_dispatcher_feed(runtime, selected, held):
    later = late_by_20(runtime)
    runner = commands.operations(later)
    tick(later, {}, runner)

    move = toys.move_call(selected).model_copy(update={"args": {"order": "o3", "to": "e2"}})
    commands.execute(later, move, DISPATCHER)
    held.set()

    assert [operation.state for operation in settle(runner)] == ["failed"]
    assert runner.notifications() == ()
