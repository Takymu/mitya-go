import threading
from datetime import date
import time
from dataclasses import dataclass, replace

import pytest
from pydantic import BaseModel

from planner.kernel import KERNEL
from planner.kernel.api import Query
from planner.kernel.changes import REDO, UNDO, Actor, Block, CommandCall, Committed, Conflict, Put, Reply
from planner.kernel.evaluation import Violation
from planner.kernel.messages import message
from planner.kernel.records import Day, Event, Point, PositionFact, RecordType, StatusFact
from planner.kernel.runtime.commands import (
    MAX_BODY_BYTES,
    Rejected,
    ask,
    execute,
    fact_problems,
    intake,
    operations,
    resolve_actor,
)
from tests.kernel.runtime.world import DAY, DISPATCHER, OTHER, PLAN


@dataclass(frozen=True)
class Note:
    id: str
    text: str


def call(name="edit.move", **fields):
    values = {"plan_id": PLAN.id, "expected_version": PLAN.version, "request_id": "r1", "args": {}} | fields
    return CommandCall(name=name, **values)


def swap(args, view):
    return [Put(replace(view.plan, routes={"e1": ("o2", "o1")}))]


def test_command_changes_land_as_one_entry_with_a_new_plan_version(world):
    world.command("edit.move", swap)

    committed = execute(world.runtime, call(), DISPATCHER)

    assert committed == Committed(seq=1, day_id="d1", plan_id=PLAN.id, version=2)
    assert world.plan().routes == {"e1": ("o2", "o1")} and world.plan().version == 2
    [entry] = world.store.journal(DAY.id)
    assert (entry.actor, entry.action, entry.request_id) == (DISPATCHER, "edit.move", "r1")
    assert entry.digest == call().digest()


def test_replayed_request_returns_the_earlier_result_without_a_new_entry(world):
    world.command("edit.move", swap)
    first = execute(world.runtime, call(), DISPATCHER)

    again = execute(world.runtime, call(), DISPATCHER)

    assert again == first and len(world.store.journal(DAY.id)) == 1
    assert world.store.reply("r1", DISPATCHER) == first and world.store.reply("r1", OTHER) is None


def test_reused_request_id_with_other_content_is_rejected(world):
    world.command("edit.move", swap)
    execute(world.runtime, call(), DISPATCHER)

    reused = execute(world.runtime, call(args={"order": "o2"}), DISPATCHER)

    assert reused == Rejected(reasons=(message(KERNEL, "request.reused", request_id="r1"),))
    assert len(world.store.journal(DAY.id)) == 1


def test_same_request_id_from_another_actor_is_a_new_command(world):
    world.command("edit.move", swap)
    execute(world.runtime, call(), DISPATCHER)

    other = execute(world.runtime, call(expected_version=2), OTHER)

    assert other.seq == 2 and other.version == 3


def test_stale_plan_version_is_a_conflict_and_changes_nothing(world):
    world.command("edit.move", swap)

    stale = execute(world.runtime, call(expected_version=0), DISPATCHER)

    reason = message(KERNEL, "conflict", plan=PLAN.id, expected=0, actual=1)
    assert stale == Conflict(plan_id=PLAN.id, expected=0, actual=1, reason=reason)
    assert world.store.journal(DAY.id) == () and world.plan() == PLAN


def test_handler_block_is_rejected_with_its_reason(world):
    reason = message("edit", "pinned", order="o1")
    world.command("edit.move", lambda args, view: Block(reason))

    assert execute(world.runtime, call(), DISPATCHER) == Rejected(reasons=(reason,))
    assert world.store.journal(DAY.id) == ()


def test_validator_violations_reject_the_command(world):
    world.command("edit.move", swap)
    world.violations.append(Violation(message(KERNEL, "violation.past", engineer_id="e1", order_id="o1")))

    rejected = execute(world.runtime, call(), DISPATCHER)

    assert rejected == Rejected(violations=tuple(world.violations))
    assert world.evaluated[0][0] == {"e1": ("o2", "o1")}
    assert world.plan() == PLAN


def test_reply_result_goes_to_the_client(world):
    world.command("edit.move", lambda args, view: Reply(changes=tuple(swap(args, view)), result={"link": "x"}))

    assert execute(world.runtime, call(), DISPATCHER).result == {"link": "x"}


def test_empty_change_list_commits_without_a_new_version(world):
    world.command("edit.move", lambda args, view: [])

    assert execute(world.runtime, call(), DISPATCHER) == Committed(seq=0, day_id="d1", plan_id=PLAN.id, version=1)
    assert world.store.journal(DAY.id) == () and world.plan() == PLAN


def test_client_minute_can_only_move_now_later_than_the_day_clock(world):
    world.command("edit.move", lambda args, view: [])

    execute(world.runtime, call(at=600, request_id="later"), DISPATCHER)
    execute(world.runtime, call(at=60, request_id="earlier"), DISPATCHER)

    assert world.states == [600 * 60, 8 * 3600]


def test_facts_outside_their_ranges_are_rejected():
    fact = PositionFact(engineer_id="e1", at_s=90000, point=Point(lat=91, lon=-181))
    status = StatusFact(engineer_id="e1", order_id="o1", status="arrived", at_s=-1)

    assert fact_problems([Put(fact), Put(status)]) == (
        message(KERNEL, "fact.range", field="latitude", value=91),
        message(KERNEL, "fact.range", field="longitude", value=-181),
        message(KERNEL, "fact.range", field="at_s", value=90000),
        message(KERNEL, "fact.range", field="at_s", value=-1),
    )


def test_foreign_changes_are_rejected(world):
    world.command("edit.move", swap)
    world.foreign.append(message(KERNEL, "change.foreign", plugin="edit", kind="other.pin"))

    assert execute(world.runtime, call(), DISPATCHER) == Rejected(reasons=tuple(world.foreign))
    assert world.plan() == PLAN


def test_before_command_hook_blocks_the_command(world):
    reason = message("guard", "device.other-engineer")
    world.command("edit.move", swap)
    world.hook("before:command", "guard", lambda moment, view: Block(reason) if moment.command.name else None)

    assert execute(world.runtime, call(), DISPATCHER) == Rejected(reasons=(reason,))
    assert world.plan() == PLAN


def test_after_command_hook_changes_are_grouped_by_cause(world):
    world.command("edit.move", swap)
    world.hook("after:command", "rating", lambda moment, view: [Put(Note(id=moment.plan.id, text="moved"))])

    committed = execute(world.runtime, call(), DISPATCHER)

    command, hook = world.store.journal(DAY.id)
    assert (hook.actor, hook.action, hook.cause) == (Actor(kind="plugin", id="rating"), "after:command", command.seq)
    assert committed.seq == command.seq and world.store.records(DAY.id).get(Note, PLAN.id).text == "moved"


def test_event_from_a_command_passes_the_before_event_gate_and_leaves_after_event_to_a_compute(world):
    event = Event(id="ev1", at=600, kind="order-cancelled", data={"order_id": "o1"})
    world.command("edit.cancel", lambda args, view: [Put(event), Put(Note(id="o1", text="cancelled"))])
    seen = []
    world.hook("before:event", "urgent", lambda moment, view: seen.append(moment.event.id))
    world.hook("after:event", "urgent", lambda moment, view: [Put(Note(id="o9", text=moment.event.id))])

    execute(world.runtime, call("edit.cancel", plan_id=None, expected_version=None, day_id=DAY.id), DISPATCHER)

    [command] = world.store.journal(DAY.id)
    assert command.changes == (Put(event), Put(Note(id="o1", text="cancelled")))
    assert world.store.records(DAY.id).get(Note, "o9") is None
    assert seen == ["ev1"] and world.evaluated == []


def test_event_with_bad_data_is_rejected(world):
    event = Event(id="ev1", at=600, kind="order-postponed", data={"order_id": "o1"})
    world.command("edit.postpone", lambda args, view: [Put(event)])

    rejected = execute(
        world.runtime, call("edit.postpone", plan_id=None, expected_version=None, day_id=DAY.id), DISPATCHER
    )

    assert rejected == Rejected(reasons=(message(KERNEL, "event.data", kind="order-postponed", event="ev1"),))


def test_before_event_hook_blocks_the_command(world):
    reason = message("urgent", "closed")
    event = Event(id="ev1", at=600, kind="order-cancelled", data={"order_id": "o1"})
    world.command("edit.cancel", lambda args, view: [Put(event)])
    world.hook("before:event", "urgent", lambda moment, view: Block(reason))

    rejected = execute(
        world.runtime, call("edit.cancel", plan_id=None, expected_version=None, day_id=DAY.id), DISPATCHER
    )

    assert rejected == Rejected(reasons=(reason,)) and world.store.journal(DAY.id) == ()


def undo(request_id="u1", name=UNDO, **fields):
    return CommandCall(name=name, day_id=DAY.id, request_id=request_id, **fields)


def undo_plan(version, request_id="u1", name=UNDO):
    return undo(request_id, name, plan_id=PLAN.id, expected_version=version)


def test_undo_reverts_the_last_command_with_its_hook_changes(world):
    world.command("edit.move", swap)
    world.hook("after:command", "rating", lambda moment, view: [Put(Note(id="o1", text="moved"))])
    moved = execute(world.runtime, call(), DISPATCHER)

    undone = execute(world.runtime, undo_plan(2), DISPATCHER)

    entry = world.store.journal(DAY.id)[-1]
    assert (entry.action, entry.reverts, entry.seq) == (UNDO, moved.seq, undone.seq)
    assert world.plan() == replace(PLAN, version=3)
    assert world.store.records(DAY.id).get(Note, "o1") is None


def test_redo_applies_the_undone_command_again(world):
    world.command("edit.move", swap)
    execute(world.runtime, call(), DISPATCHER)
    undone = execute(world.runtime, undo_plan(2), DISPATCHER)

    execute(world.runtime, undo_plan(3, "r2", REDO), DISPATCHER)

    assert world.store.journal(DAY.id)[-1].reverts == undone.seq
    assert world.plan() == replace(PLAN, version=4, routes={"e1": ("o2", "o1")})


def test_nothing_to_undo_or_redo_is_rejected(world):
    assert execute(world.runtime, undo(), DISPATCHER) == Rejected(reasons=(message(KERNEL, "undo.nothing"),))
    assert execute(world.runtime, undo("r2", REDO), DISPATCHER) == Rejected(reasons=(message(KERNEL, "redo.nothing"),))


def test_undo_is_refused_when_someone_else_changed_the_records_later(world):
    world.command("edit.move", swap)
    execute(world.runtime, call(), DISPATCHER)
    execute(world.runtime, call(expected_version=2), OTHER)

    refused = execute(world.runtime, undo(), DISPATCHER)

    assert refused == Rejected(reasons=(message(KERNEL, "undo.changed"),))
    assert world.plan().version == 3


def test_undo_is_refused_when_a_global_record_changed_later_in_another_day(world):
    tomorrow = Day(id="d2", date="2026-10-20")
    world.store.day_list = (DAY, tomorrow)
    world.store.global_kinds = (Note,)
    world.record_types.append(RecordType(kind="device.binding", cls=Note, scope="global"))
    world.command("edit.bind", lambda args, view: [Put(Note(id="e1", text=args["device"]))])
    bind = {"plan_id": None, "expected_version": None, "name": "edit.bind"}
    execute(world.runtime, call(day_id=DAY.id, args={"device": "a"}, **bind), DISPATCHER)
    world.clock = "2026-10-19T09:00:00+03:00"
    execute(world.runtime, call(day_id=tomorrow.id, args={"device": "b"}, **bind), OTHER)

    refused = execute(world.runtime, undo(), DISPATCHER)

    assert refused == Rejected(reasons=(message(KERNEL, "undo.changed"),))
    assert world.store.records(DAY.id).get(Note, "e1").text == "b"


def test_commands_are_applied_one_at_a_time(world):
    inside = []

    def slow(args, view):
        inside.append("in")
        time.sleep(0.05)
        inside.append("out")
        return []

    world.command("edit.slow", slow)
    calls = [call("edit.slow", request_id=f"r{index}") for index in range(2)]
    threads = [threading.Thread(target=execute, args=(world.runtime, item, DISPATCHER)) for item in calls]
    [thread.start() for thread in threads]
    [thread.join() for thread in threads]

    assert inside == ["in", "out", "in", "out"]


def test_actor_without_token_is_the_session(world):
    view = world.view()

    assert resolve_actor(view, None, "s9") == Actor(kind="session", id="s9")


def test_token_resolves_through_the_actor_point_or_gives_nobody(world):
    device = Actor(kind="device", id="phone", subject="e1")
    world.add("actor", "devices.token", lambda token, view: device if token == "t1" else None)

    assert resolve_actor(world.view(), "t1", "s9") == device
    assert resolve_actor(world.view(), "t2", "s9") is None


def test_query_sees_the_asked_plan_at_the_asked_minute(world):
    world.add("queries", "edit.candidates", lambda args, view: {"plan": view.plan.id, "at": view.day.at})

    assert ask(world.runtime, "edit.candidates", {"plan_id": PLAN.id, "at": 600}, DISPATCHER) == {
        "plan": "p1",
        "at": 600,
    }


def test_query_without_a_plan_sees_the_selected_plan_of_the_day(world):
    world.store.put(DAY.id, replace(PLAN, id="p2", status="selected"))
    world.add("queries", "edit.candidates", lambda args, view: view.plan.id)

    assert ask(world.runtime, "edit.candidates", {"day_id": DAY.id}, DISPATCHER) == "p2"


def test_query_without_a_day_sees_an_empty_day(world):
    world.add("queries", "import.sets", lambda args, view: [view.day.day_id, view.plan])

    assert ask(world.runtime, "import.sets", {}, DISPATCHER) == ["", None]


def test_unknown_query_or_bad_minute_is_rejected(world):
    world.add("queries", "edit.candidates", lambda args, view: [])

    assert ask(world.runtime, "edit.nothing", {}, DISPATCHER) == Rejected(
        reasons=(message(KERNEL, "query.unknown", name="edit.nothing"),)
    )
    assert ask(world.runtime, "edit.candidates", {"day_id": DAY.id, "at": 1440}, DISPATCHER) == Rejected(
        reasons=(message(KERNEL, "query.at", at="1440"),)
    )


class Window(BaseModel):
    order_id: str


def test_a_typed_query_from_the_interface_checks_its_arguments(world):
    world.add("queries", "edit.window", Query(lambda args, view: {"order_id": args["order_id"]}, Window, Window))

    assert ask(world.runtime, "edit.window", {"order_id": "o1"}, DISPATCHER) == {"order_id": "o1"}
    assert ask(world.runtime, "edit.window", {}, DISPATCHER) == Rejected(
        reasons=(message(KERNEL, "query.args", query="edit.window"),)
    )


class Strict(BaseModel):
    model_config = {"extra": "forbid", "frozen": True}
    order_id: str


def test_a_typed_query_from_the_interface_does_not_see_the_routing_keys(world):
    world.add("queries", "edit.window", Query(lambda args, view: dict(args), Strict, Strict))

    assert ask(world.runtime, "edit.window", {"day_id": DAY.id, "order_id": "o1"}, DISPATCHER) == {"order_id": "o1"}


def test_a_plain_error_inside_a_typed_query_is_not_a_reason(world):
    world.add("queries", "edit.window", Query(lambda args, view: int(args["order_id"]), Window, int))

    with pytest.raises(ValueError):
        ask(world.runtime, "edit.window", {"order_id": "x"}, DISPATCHER)


def tracker(body, headers, view):
    lat, lon, at_s = (float(part) for part in body.decode().split(","))
    return [Put(PositionFact(engineer_id=headers["x-engineer"], at_s=int(at_s), point=Point(lat=lat, lon=lon)))]


def test_intake_writes_facts_of_today_like_a_command(world):
    world.add("intake", "field.tracker", tracker)

    committed = intake(world.runtime, "field.tracker", b"55.7,37.6,30000", {"x-engineer": "e1"}, DISPATCHER)

    [entry] = world.store.journal(DAY.id)
    assert committed.seq == entry.seq and entry.action == "field.tracker" and entry.actor == DISPATCHER
    assert world.store.records(DAY.id).get(PositionFact, "e1:person:30000").point == Point(lat=55.7, lon=37.6)


def test_intake_rejects_facts_out_of_range_and_large_bodies(world):
    world.add("intake", "field.tracker", tracker)

    wrong = intake(world.runtime, "field.tracker", b"95,37.6,30000", {"x-engineer": "e1"}, DISPATCHER)
    large = intake(world.runtime, "field.tracker", b"1" * (MAX_BODY_BYTES + 1), {}, DISPATCHER)

    assert wrong == Rejected(reasons=(message(KERNEL, "fact.range", field="latitude", value=95.0),))
    assert large == Rejected(reasons=(message(KERNEL, "body.too-large", max_mb=1),))
    assert world.store.journal(DAY.id) == ()


def operation(name, **args):
    return CommandCall(name=name, day_id=DAY.id, request_id=f"op-{name}", args=args)


def finished(runner, operation_id):
    deadline = time.monotonic() + 2
    while runner.get(operation_id).state == "running" and time.monotonic() < deadline:
        time.sleep(0.005)
    return runner.get(operation_id)


def test_operation_reports_progress_and_commits_at_the_end(world):
    progress, ready = [], threading.Event()

    def scan(args, view):
        ready.wait(2)
        view.report(0.5)
        progress.append(runner.get(started.id).progress)
        return [Put(Note(id="o1", text=args["text"]))]

    world.add("operations", "whatif.scan", scan)
    runner = operations(world.runtime)

    started = runner.start(operation("whatif.scan", text="scanned"), DISPATCHER)
    ready.set()
    done = finished(runner, started.id)

    assert (started.state, progress, done.state, done.progress) == ("running", [0.5], "done", 1)
    assert world.store.records(DAY.id).get(Note, "o1").text == "scanned"
    assert [note.message for note in runner.notifications()] == [message(KERNEL, "operation.done", kind="whatif.scan")]


def test_cancelled_operation_writes_nothing(world):
    entered = threading.Event()

    def scan(args, view):
        entered.set()
        view.cancel.wait(2)
        return [Put(Note(id="o1", text="late"))]

    world.add("operations", "whatif.scan", scan)
    runner = operations(world.runtime)
    started = runner.start(operation("whatif.scan"), DISPATCHER)
    entered.wait(2)

    runner.cancel(started.id)

    assert finished(runner, started.id).state == "cancelled"
    assert world.store.journal(DAY.id) == () and runner.get("missing") is None


def test_unknown_or_failing_operation_ends_failed(world):
    world.add("operations", "whatif.broken", lambda args, view: 1 / 0)
    runner = operations(world.runtime)

    unknown = finished(runner, runner.start(operation("whatif.nothing"), DISPATCHER).id)
    broken = finished(runner, runner.start(operation("whatif.broken"), DISPATCHER).id)

    assert unknown.message == message(KERNEL, "operation.unknown", name="whatif.nothing")
    assert (unknown.state, broken.state) == ("failed", "failed")
    assert broken.message == message(KERNEL, "operation.failed", kind="whatif.broken")


def test_import_into_a_new_day_creates_it_and_runs_import_hooks(world):
    world.add(
        "importers",
        "data.beeline",
        lambda files, view: [Put(Note(id=name, text=files[name].decode())) for name in files],
    )
    world.hook("after:import", "zones", lambda moment, view: [Put(Note(id="zones", text=moment.command.name))])
    runner = operations(world.runtime)

    done = finished(runner, runner.start_import("data.beeline", {"orders.csv": b"o1"}, DISPATCHER, None).id)

    [day] = [day for day in world.store.days() if day.id != DAY.id]
    entries = world.store.journal(day.id)
    assert done.state == "done" and day.date == "2026-10-19"
    assert [(entry.action, entry.cause) for entry in entries] == [
        ("kernel.day", None),
        ("data.beeline", None),
        ("after:import", 2),
    ]
    assert world.store.records(day.id).get(Note, "orders.csv").text == "o1"


def test_an_after_hook_failure_keeps_the_commit_and_its_reply(world):
    world.command("edit.move", swap)
    world.hook("before:command", "audit", lambda moment, view: [Put(Note(id="n1", text="before"))])
    world.hook("after:command", "broken", lambda moment, view: 1 / 0)

    committed = execute(world.runtime, call(), DISPATCHER)
    again = execute(world.runtime, call(), DISPATCHER)

    assert committed == Committed(seq=1, day_id="d1", plan_id=PLAN.id, version=2) and again == committed
    assert [entry.action for entry in world.store.journal(DAY.id)] == ["edit.move", "before:command"]
    assert world.store.saved >= 1


def test_the_empty_change_reply_is_saved(world):
    world.command("edit.move", lambda args, view: [])

    execute(world.runtime, call(), DISPATCHER)

    assert world.store.saved == 1


def test_undo_without_its_plan_cannot_restore_the_plan(world):
    world.command("edit.move", swap)
    execute(world.runtime, call(), DISPATCHER)

    refused = execute(world.runtime, undo(), DISPATCHER)

    assert refused == Rejected(reasons=(message(KERNEL, "plan.other", plan=PLAN.id),))
    assert world.plan().routes == {"e1": ("o2", "o1")} and world.plan().version == 2


def test_a_command_cannot_put_a_plan_it_does_not_name(world):
    world.store.put(DAY.id, replace(PLAN, id="p2"))
    world.command("edit.move", lambda args, view: [Put(replace(PLAN, id="p2", routes={}))])

    refused = execute(world.runtime, call(), DISPATCHER)

    assert refused == Rejected(reasons=(message(KERNEL, "plan.other", plan="p2"),))


def test_intake_keys_the_replay_by_day_name_and_headers(world):
    tomorrow = Day(id="d2", date="2026-10-20")
    world.store.day_list = (DAY, tomorrow)
    world.add("intake", "field.tracker", tracker)
    body = b"55.7,37.6,30000"

    first = intake(world.runtime, "field.tracker", body, {"x-engineer": "e1"}, DISPATCHER)
    again = intake(world.runtime, "field.tracker", body, {"x-engineer": "e1"}, DISPATCHER)
    other = intake(world.runtime, "field.tracker", body, {"x-engineer": "e2"}, DISPATCHER)
    world.clock = "2026-10-20T09:00:00+03:00"
    later = intake(world.runtime, "field.tracker", body, {"x-engineer": "e1"}, DISPATCHER)

    assert again == first and other.seq == 2 and isinstance(later, Committed)
    assert world.store.records(DAY.id).get(PositionFact, "e2:person:30000") is not None
    assert len(world.store.journal(tomorrow.id)) == 1


def test_intake_writes_into_the_day_with_the_selected_plan(world):
    stray = Day(id="a-old", date=DAY.date)
    world.store.day_list = (stray, DAY)
    world.store.put(DAY.id, replace(PLAN, status="selected"))
    world.add("intake", "field.tracker", tracker)

    intake(world.runtime, "field.tracker", b"55.7,37.6,30000", {"x-engineer": "e1"}, DISPATCHER)

    assert world.store.journal(stray.id) == () and len(world.store.journal(DAY.id)) == 1


def test_operation_commits_by_the_command_rules_of_its_plan(world):
    world.add("operations", "whatif.scan", swap)
    runner = operations(world.runtime)
    stale = CommandCall(name="whatif.scan", plan_id=PLAN.id, expected_version=99, request_id="o1")
    fresh = stale.model_copy(update={"expected_version": 1, "request_id": "o2"})

    refused = finished(runner, runner.start(stale, DISPATCHER).id)
    done = finished(runner, runner.start(fresh, DISPATCHER).id)

    assert (refused.state, done.state) == ("failed", "done")
    assert world.plan().version == 2 and world.evaluated[0][0] == {"e1": ("o2", "o1")}


def test_a_failed_import_into_a_new_day_leaves_no_day(world):
    runner = operations(world.runtime)

    failed = finished(runner, runner.start_import("data.missing", {"orders.csv": b"o1"}, DISPATCHER, None).id)

    assert failed.state == "failed" and world.store.days() == (DAY,) and world.store.saved >= 1


def test_reply_result_is_kept_in_its_json_form(world):
    world.command("edit.move", lambda args, view: Reply(changes=(), result={"when": date(2026, 10, 19)}))

    assert execute(world.runtime, call(), DISPATCHER).result == {"when": "2026-10-19"}


def test_intake_writes_into_the_latest_run_of_the_day(world):
    rerun = Day(id="d1-run2", date=DAY.date, run_of=DAY.id)
    world.store.day_list = (DAY, rerun)
    world.store.put(DAY.id, replace(PLAN, status="selected"))
    world.add("intake", "field.tracker", tracker)

    intake(world.runtime, "field.tracker", b"55.7,37.6,30000", {"x-engineer": "e1"}, DISPATCHER)

    assert world.store.journal(DAY.id) == () and len(world.store.journal(rerun.id)) == 1
