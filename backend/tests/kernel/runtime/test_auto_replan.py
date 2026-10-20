import threading
import time
from dataclasses import replace

import pytest

from planner.kernel.changes import CommandCall, Conflict, Put
from planner.kernel.messages import message
from planner.kernel.records import Plan, PositionFact, StatusFact
from planner.kernel.runtime import commands, day, drift
from planner.kernel.runtime.commands import tick
from planner.kernel.runtime.day import KERNEL_ACTOR
from planner.kernel.runtime.read import answer
from planner.kernel.runtime.store import open_store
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


def later_with_cooldown(runtime):
    later = late_by_20(runtime)
    deployer = runtime.deployer.model_copy(update={"settings": {"kernel": {"drift_cooldown_min": 30}}})
    return replace(later, deployer=deployer)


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


def test_a_gps_mark_keeps_the_automatic_draft_valid(runtime, selected):
    later = late_by_20(runtime)
    runner = commands.operations(later)
    tick(later, {}, runner)
    draft = wait_for_drafts(later)[0]
    settle(runner)

    record(later, PositionFact("e1", 565 * 60, toys.DEPOT))

    assert drift.pending(later, DAY.id, selected.id) == draft
    view = answer(later, DISPATCHER, "kernel.day", {"day_id": DAY.id})
    assert view.drift is not None and view.drift.plan.id == draft.id


def test_a_status_fact_that_matches_the_plan_keeps_the_automatic_draft_valid(runtime, selected):
    later = late_by_20(runtime)
    runner = commands.operations(later)
    tick(later, {}, runner)
    draft = wait_for_drafts(later)[0]
    settle(runner)

    record(later, StatusFact("e2", "o2", "finished", 575 * 60))

    assert drift.pending(later, DAY.id, selected.id) == draft


def test_simultaneous_status_facts_each_check_their_own_stage(runtime, selected):
    later = late_by_20(runtime)
    runner = commands.operations(later)
    tick(later, {}, runner)
    draft = wait_for_drafts(later)[0]
    settle(runner)
    planned = day.schedule(later, later.store.records(DAY.id), draft).routes["e2"]
    visit = next(visit for visit in planned.visits if visit.order_id == "o4")

    record(
        later,
        StatusFact("e2", "o4", "started", visit.start * 60),
        StatusFact("e2", "o4", "finished", visit.start * 60),
    )

    assert drift.pending(later, DAY.id, selected.id) is None


def test_a_drift_draft_kept_valid_by_a_matching_fact_can_be_selected(runtime, selected):
    later = late_by_20(runtime)
    runner = commands.operations(later)
    tick(later, {}, runner)
    draft = wait_for_drafts(later)[0]
    settle(runner)
    record(later, StatusFact("e2", "o2", "finished", 575 * 60))

    chosen = day.select(later, DISPATCHER, draft.id)

    assert not isinstance(chosen, Conflict)
    assert runtime.store.records(DAY.id).get(Plan, draft.id).status == "selected"


def test_a_valid_drift_parent_does_not_exempt_a_new_fact_from_compute_admission(runtime, selected):
    later = late_by_20(runtime)
    runner = commands.operations(later)
    tick(later, {}, runner)
    parent = wait_for_drafts(later)[0]
    settle(runner)
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=parent.params, base_id=parent.id, at_s=563 * 60)
    outcome = day.compute(later, request)
    routes = {
        engineer: tuple(order for order in orders if order != "o4")
        for engineer, orders in outcome.plan.routes.items()
    }
    routes["e1"] = (*routes["e1"], "o4")
    outcome = replace(outcome, plan=replace(outcome.plan, routes=routes))
    planned = day.schedule(later, later.store.records(DAY.id), parent).routes["e2"]
    visit = next(visit for visit in planned.visits if visit.order_id == "o4")
    record(later, StatusFact("e2", "o4", "started", visit.start * 60))

    assert drift.valid(later, DAY.id, parent)
    assert day.stale(later, DAY.id, outcome.plan.basis, parent.id, selecting=True) is None
    assert isinstance(day.commit(later, request, outcome), Conflict)


def test_a_status_fact_with_20_more_minutes_of_delay_makes_the_draft_stale(runtime, selected):
    later = later_with_cooldown(runtime)
    runner = commands.operations(later)
    tick(later, {}, runner)
    draft = wait_for_drafts(later)[0]
    settle(runner)

    later = at(later, 583)
    record(later, started("e1", "o1", 583))

    assert drift.pending(later, DAY.id, selected.id) is None
    assert answer(later, DISPATCHER, "kernel.day", {"day_id": DAY.id}).drift is None
    runner = replace(runner, runtime=at(later, 588))
    tick(runner.runtime, {}, runner)
    assert len(automatic(runner)) == 1
    runner = replace(runner, runtime=at(later, 594))
    tick(runner.runtime, {}, runner)
    assert len(automatic(runner)) == 2
    settle(runner)


def test_an_automatic_draft_made_stale_by_a_later_fact_stops_blocking_and_leaves_the_day(runtime, selected):
    later = later_with_cooldown(runtime)
    first = commands.operations(later)
    tick(later, {}, first)
    wait_for_drafts(later)
    settle(first)

    later = at(later, 583)
    record(later, started("e1", "o1", 583))

    assert answer(later, DISPATCHER, "kernel.day", {"day_id": DAY.id}).drift is None
    first = replace(first, runtime=at(later, 588))
    tick(first.runtime, {}, first)
    assert len(automatic(first)) == 1
    first = replace(first, runtime=at(later, 594))
    tick(first.runtime, {}, first)
    assert len(automatic(first)) == 2
    settle(first)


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


def test_the_cooldown_holds_a_fresh_drift_after_an_unanswered_draft_until_it_ends(runtime, selected, tmp_path):
    later = later_with_cooldown(runtime)
    runner = commands.operations(later)
    tick(later, {}, runner)
    wait_for_drafts(later)
    settle(runner)
    later = at(later, 583)
    record(later, started("e1", "o1", 583))

    runner = replace(runner, runtime=at(later, 588))
    tick(runner.runtime, {}, runner)
    held_back = len(automatic(runner))
    runner = replace(runner, runtime=at(later, 594))
    tick(runner.runtime, {}, runner)

    assert (held_back, len(automatic(runner))) == (1, 2)
    settle(runner)
    found = drafts(later)
    assert len(found) == 2
    runner.runtime.store.close()
    reopened = replace(
        runner.runtime,
        store=open_store(tmp_path / "store", runner.runtime.registry((*toys.PLUGINS, "toy-stamp")).record_types()),
    )
    replacement = reopened.store.records(DAY.id).get(Plan, found[-1].id)
    assert replacement == found[-1]
    assert drift.valid(reopened, DAY.id, replacement)
    assert drift.pending(reopened, DAY.id, selected.id) == replacement


def test_a_failed_automatic_compute_stays_out_of_the_dispatcher_feed(runtime, selected, held):
    later = late_by_20(runtime)
    runner = commands.operations(later)
    tick(later, {}, runner)

    move = toys.move_call(selected).model_copy(update={"args": {"order": "o3", "to": "e2"}})
    commands.execute(later, move, DISPATCHER)
    held.set()

    assert [operation.state for operation in settle(runner)] == ["failed"]
    assert runner.notifications() == ()
