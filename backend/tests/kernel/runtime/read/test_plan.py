import sys
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import replace

from planner.kernel import KERNEL
from planner.kernel.changes import UNDO, Actor, Put
from planner.kernel.evaluation import Evaluation, Explanation
from planner.kernel.messages import message
from planner.kernel.records import Event, Plan, Point, PositionFact
from planner.kernel.runtime import commands, day
from planner.kernel.runtime.commands import Rejected
from planner.kernel.runtime.read import answer
from planner.kernel.settings import Layer
from planner.kernel.views import Edit, Unplaced
from tests.kernel.runtime.test_end_to_end import (
    CLOCK,
    DAY,
    DEPOT,
    DISPATCHER,
    PLUGINS,
    READY_AT,
    module,
    move_call,
    reversal,
    runtime,
    selected,
    stored,
)


def why(evaluation, view):
    for order_id in evaluation.unassigned:
        yield Explanation(message("toy-why", "late", order=order_id), order_id=order_id)
        yield Explanation(message("toy-why", "far", order=order_id), order_id=order_id)


WHY = module("toy-why", lambda api: api.add("explanations", why))


def test_unknown_day_is_rejected(runtime):
    found = answer(runtime, DISPATCHER, "kernel.plan", {"day_id": "nope"})

    assert found == Rejected(reasons=(message(KERNEL, "day.missing", day="nope"),))


def test_unknown_plan_is_rejected(runtime):
    found = answer(runtime, DISPATCHER, "kernel.plan", {"day_id": DAY.id, "plan_id": "nope"})

    assert found == Rejected(reasons=(message(KERNEL, "plan.missing", plan="nope"),))


def test_day_without_plan_lists_the_pool_as_unplaced(runtime):
    found = answer(runtime, DISPATCHER, "kernel.plan", {"day_id": DAY.id})

    assert (found.day, found.plan, found.routes, found.edits, found.undo, found.redo) == (DAY, None, {}, (), None, None)
    assert found.unassigned == tuple(Unplaced(order_id=f"o{index}", reason=None) for index in range(1, 5))
    assert [(order.id, order.service_min) for order in found.orders] == [(f"o{i}", 30) for i in range(1, 5)]
    assert [(item.id, item.mode, item.start, item.ready_at) for item in found.engineers] == [
        ("e1", "car", DEPOT, READY_AT),
        ("e2", "car", DEPOT, READY_AT),
    ]
    assert [item.window.start for item in found.engineers] == [READY_AT, READY_AT]


def test_selected_plan_comes_with_the_validator_schedule(runtime, selected):
    found = answer(runtime, DISPATCHER, "kernel.plan", {"day_id": DAY.id})

    assert found.plan == stored(runtime, selected.id) and found.instance_hash == selected.instance_id != ""
    assert {key: [visit.order_id for visit in route.visits] for key, route in found.routes.items()} == {
        "e1": ["o1", "o3"],
        "e2": ["o2", "o4"],
    }
    assert found.routes["e1"].visits[0].depart == READY_AT
    assert found.unassigned == () and found.violations == ()
    assert {metric.key: metric.value for metric in found.metrics}["kernel.placed"] == 4


def test_a_move_is_an_edit_the_same_dispatcher_can_undo(runtime, selected):
    moved = commands.execute(runtime, move_call(selected), DISPATCHER)
    args = {"day_id": DAY.id, "plan_id": selected.id}

    mine = answer(runtime, DISPATCHER, "kernel.plan", args)
    theirs = answer(runtime, Actor(kind="session", id="s2"), "kernel.plan", args)

    move = Edit(seq=moved.seq, at=mine.edits[-1].at, actor=DISPATCHER, action="toy-edit.move", reverts=None)
    assert (mine.edits, mine.undo, mine.redo) == ((move,), move, None)
    assert (theirs.undo, theirs.redo) == (None, None)


def test_calculation_and_selection_are_not_edits(runtime, selected):
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=day.params_for(runtime, ()))
    other = day.commit(runtime, request, day.compute(runtime, request))
    day.select(runtime, DISPATCHER, other.id)
    plans = (selected, other)

    found = [answer(runtime, DISPATCHER, "kernel.plan", {"day_id": DAY.id, "plan_id": item.id}) for item in plans]

    assert [view.edits for view in found] == [(), ()]


def test_an_undone_move_is_offered_for_redo(runtime, selected):
    moved = commands.execute(runtime, move_call(selected), DISPATCHER)
    undone = commands.execute(runtime, reversal(UNDO, selected.id, moved.version), DISPATCHER)

    found = answer(runtime, DISPATCHER, "kernel.plan", {"day_id": DAY.id})

    assert found.undo.action == "kernel.select"
    assert (found.redo.seq, found.redo.action, found.redo.reverts) == (undone.seq, UNDO, moved.seq)


def test_an_undo_in_another_plan_is_not_offered_for_redo(runtime, selected):
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=day.params_for(runtime, ()))
    other = day.commit(runtime, request, day.compute(runtime, request))
    moved = commands.execute(runtime, move_call(selected), DISPATCHER)
    commands.execute(runtime, reversal(UNDO, selected.id, moved.version), DISPATCHER)

    found = answer(runtime, DISPATCHER, "kernel.plan", {"day_id": DAY.id, "plan_id": other.id})

    assert (found.undo, found.redo) == (None, None)


def test_an_unplaced_order_carries_the_first_explanation(runtime, monkeypatch):
    monkeypatch.setitem(sys.modules, WHY.__name__, WHY)
    params = day.params_for(runtime, (Layer(name="plan", plugins=(*PLUGINS, "toy-why")),))
    manual = Plan(id="manual", day_id=DAY.id, version=1, routes={"e1": ("o1", "o2", "o3")}, params=params, basis=1)
    runtime.store.apply(DAY.id, DISPATCHER, "toy-edit.draw", [Put(manual)], CLOCK)

    found = answer(runtime, DISPATCHER, "kernel.plan", {"day_id": DAY.id, "plan_id": "manual"})

    assert found.unassigned == (Unplaced(order_id="o4", reason=message("toy-why", "late", order="o4")),)


def test_an_engineer_who_has_left_starts_where_the_validator_starts_him(runtime):
    mark = Point(55.70, 37.50)
    delay = Event(id="late-e1", at=500, kind="engineer-delayed", data={"engineer_id": "e1", "minutes": 160})
    facts = [Put(PositionFact("e1", 30000, mark)), Put(delay)]
    entry = runtime.store.apply(DAY.id, DISPATCHER, "toy-edit.mark", facts, CLOCK)
    params = day.params_for(runtime, ())
    manual = Plan(
        id="manual", day_id=DAY.id, version=1, routes={"e1": ("o1",)}, params=params, basis=entry.seq, planned_from=540
    )
    runtime.store.apply(DAY.id, DISPATCHER, "toy-edit.draw", [Put(manual)], CLOCK)

    found = answer(runtime, DISPATCHER, "kernel.plan", {"day_id": DAY.id, "plan_id": "manual"})

    e1 = next(item for item in found.engineers if item.id == "e1")
    assert (e1.start, e1.ready_at) == (mark, 660)
    assert found.routes["e1"].visits[0].depart == 660


def test_selecting_a_plan_does_not_freeze_its_own_first_visits(runtime):
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=day.params_for(runtime, ()), at_s=36000)
    plan = day.commit(runtime, request, day.compute(runtime, request))
    args = {"day_id": DAY.id, "plan_id": plan.id}
    draft = answer(runtime, DISPATCHER, "kernel.plan", args)
    day.select(runtime, DISPATCHER, plan.id)

    found = answer(runtime, DISPATCHER, "kernel.plan", args)

    assert (found.orders, found.engineers) == (draft.orders, draft.engineers)
    assert [order.service_min for order in found.orders] == [30, 30, 30, 30]
    assert [item.window.start for item in found.engineers] == [600, 600]
    assert [route.visits[0].depart for route in found.routes.values()] == [600, 600]


def test_a_read_during_a_command_returns_the_schedule_the_command_stores(runtime, selected):
    plan = stored(runtime, selected.id)
    moved = replace(plan, version=plan.version + 1, routes={"e1": ("o3",), "e2": ("o2", "o4", "o1")})
    scheduled = Evaluation(routes={}, unassigned=("o1", "o2", "o3", "o4"))
    with ThreadPoolExecutor(1) as pool, day.QUEUE:
        runtime.store.apply(DAY.id, DISPATCHER, "toy-edit.move", [Put(moved)], CLOCK)
        reading = pool.submit(answer, runtime, DISPATCHER, "kernel.plan", {"day_id": DAY.id, "plan_id": plan.id})
        wait([reading], timeout=0.2)
        runtime.store.cache(plan.id, moved.version, scheduled)

    assert (reading.result().routes, reading.result().plan.version) == ({}, moved.version)
    assert runtime.store.cached(plan.id, moved.version) == scheduled
