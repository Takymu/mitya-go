import sys
from dataclasses import dataclass
from functools import cache

import pytest
from planner.kernel.changes import UNDO, Actor, CommandCall, Committed, Conflict, Put
from planner.kernel.messages import message
from planner.kernel.records import Event, Plan
from planner.kernel.runtime import commands, day, loader
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime, RuntimeView, open_view
from planner.kernel.settings import Layer
from planner.kernel.terms import Allowed, SyncVisit
from planner.kernel.vocabulary import Solution, Supports
from planner.plugins.manual_edit.edits import Pin

from tests.kernel.runtime.test_end_to_end import (
    CLOCK,
    DAY,
    ENGINEERS,
    ORDERS,
    TOYS,
    Greedy,
    module,
)

DISPATCHER = Actor(kind="session", id="s1")
RULES = module(
    "toy-rules",
    lambda api: api.add("constraints", lambda view, nodes: [Allowed("o1", frozenset({"e1"}))]),
    uses=("allowed",),
)
ENGINE = module(
    "toy-solver",
    lambda api: api.add("engine", Greedy()),
    provides=("engine",),
    requires=("instance", "travel-time"),
    supports=Supports(features=frozenset({"order-window", "route-window", "drop-price", "allowed"})),
)
PLUGINS = ("toy-start", "toy-travel", "toy-duration", "toy-coverage", "toy-rules", "toy-solver", "manual-edit")


@dataclass(frozen=True)
class TwoCrews:
    def solve(self, instance, progress, view):
        return Solution(instance_id=instance.id, routes={"e1": ("o1", "o3"), "e2": ("o3", "o2", "o4")})


SYNC = module(
    "toy-sync", lambda api: api.add("constraints", lambda view, nodes: [SyncVisit("o3", 600)]), uses=("sync-visit",)
)
CREWS = module(
    "toy-crews",
    lambda api: api.add("engine", TwoCrews()),
    provides=("engine",),
    requires=("instance", "travel-time"),
    supports=Supports(features=frozenset({"order-window", "route-window", "drop-price", "sync-visit"})),
)


def opened(tmp_path, monkeypatch, plugins):
    for plugin in (*TOYS, RULES, ENGINE, SYNC, CREWS):
        monkeypatch.setitem(sys.modules, plugin.__name__, plugin)
    deployer = Layer(name="deployer", plugins=plugins, settings={"kernel": {"tiers": ["pinned", "main"]}})
    registry = cache(lambda plugins: loader.load(plugins, deployer, tmp_path / "data", tmp_path / "cache"))
    store = open_store(tmp_path / "store", registry(plugins).record_types())
    store.apply(DAY.id, DISPATCHER, "kernel.import", [Put(DAY), *map(Put, ENGINEERS), *map(Put, ORDERS)], CLOCK)
    return Runtime(store=store, registry=registry, deployer=deployer, clock=lambda: CLOCK)


def computed(runtime):
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=day.params_for(runtime, ()))
    made = day.commit(runtime, request, day.compute(runtime, request))
    day.select(runtime, DISPATCHER, made.id)
    return stored(runtime, made.id)


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    return opened(tmp_path, monkeypatch, PLUGINS)


@pytest.fixture
def plan(runtime):
    return computed(runtime)


def stored(runtime, plan_id):
    return runtime.store.records(DAY.id).get(Plan, plan_id)


def edit(runtime, plan, name, request_id="r1", at=None, **args):
    current = stored(runtime, plan.id)
    call = CommandCall(
        name=f"manual-edit.{name}",
        plan_id=plan.id,
        expected_version=current.version,
        request_id=request_id,
        at=at,
        args=args,
    )
    return commands.execute(runtime, call, DISPATCHER)


def test_the_computed_day_places_every_order(runtime, plan):
    assert runtime.registry(PLUGINS).statuses["manual-edit"].enabled
    assert plan.routes == {"e1": ("o1", "o3"), "e2": ("o2", "o4")}


def test_a_move_to_the_best_place_takes_the_shortest_route_without_violations(runtime, plan):
    committed = edit(runtime, plan, "move", order_id="o3", engineer_id="e2")

    assert committed.version == plan.version + 1
    assert stored(runtime, plan.id).routes == {"e1": ("o1",), "e2": ("o2", "o3", "o4")}
    assert stored(runtime, plan.id).origin == "manual"


def ctrl_z(runtime, plan, request_id):
    current = stored(runtime, plan.id)
    call = CommandCall(name=UNDO, plan_id=plan.id, expected_version=current.version, request_id=request_id)
    return commands.execute(runtime, call, DISPATCHER)


def pin(runtime, name="pin", request_id="d1", **args):
    call = CommandCall(name=f"manual-edit.{name}", day_id=DAY.id, request_id=request_id, args=args)
    return commands.execute(runtime, call, DISPATCHER)


def pinned(runtime, day_id=DAY.id):
    return [item.id for item in runtime.store.records(day_id).all(Pin)]


def test_ctrl_z_reverts_only_the_last_edit_of_the_plan(runtime, plan):
    edit(runtime, plan, "move", order_id="o3", engineer_id="e2")
    pin(runtime, order_id="o1")
    edit(runtime, plan, "unassign", request_id="r2", order_id="o4")

    ctrl_z(runtime, plan, "z1")
    after_first = stored(runtime, plan.id).routes
    ctrl_z(runtime, plan, "z2")

    assert after_first == {"e1": ("o1",), "e2": ("o2", "o3", "o4")}
    assert stored(runtime, plan.id).routes == {"e1": ("o1", "o3"), "e2": ("o2", "o4")} and pinned(runtime) == ["o1"]


def reasons(answer):
    return [reason.key for reason in answer.reasons]


def test_started_visits_cannot_be_moved_or_jumped_over(runtime, plan):
    started = edit(runtime, plan, "move", at=560, order_id="o1", engineer_id="e2")
    jumped = edit(runtime, plan, "move", request_id="r2", at=560, order_id="o3", engineer_id="e2", position=0)
    behind = edit(runtime, plan, "move", request_id="r3", at=560, order_id="o3", engineer_id="e2", position=1)

    assert reasons(started) == ["manual-edit.move.frozen"]
    assert reasons(jumped) == ["manual-edit.move.before-frozen"]
    assert stored(runtime, plan.id).routes == {"e1": ("o1",), "e2": ("o2", "o3", "o4")} and behind.version


def test_an_unavailable_engineer_takes_no_new_orders(runtime, plan):
    gone = Event(id="e2-off", at=470, kind="engineer-unavailable", data={"engineer_id": "e2"})
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.event", [Put(gone)], CLOCK)

    refused = edit(runtime, plan, "move", order_id="o3", engineer_id="e2")

    assert refused.reasons[0] == message("manual-edit", "move.closed", engineer="Петров")


def test_a_violation_elsewhere_does_not_hide_the_room_the_move_has(runtime, plan):
    gone = Event(id="e1-off", at=470, kind="engineer-unavailable", data={"engineer_id": "e1"})
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.event", [Put(gone)], CLOCK)

    rows = {row["engineer_id"]: row for row in candidates(runtime, plan, "o3")}
    refused = edit(runtime, plan, "move", order_id="o3", engineer_id="e2")

    assert rows["e2"]["feasible"] is True and rows["e2"]["preview"]["e2"] == ["o2", "o3", "o4"]
    assert reasons(refused) == []
    assert [(item.message.key, item.order_id) for item in refused.violations] == [("kernel.violation.allowed", "o1")]


def test_a_two_crew_order_moves_one_crew_and_keeps_the_other(tmp_path, monkeypatch):
    runtime = opened(tmp_path, monkeypatch, (*PLUGINS[:4], "toy-sync", "toy-crews", "manual-edit"))
    plan = computed(runtime)

    rows = {row["engineer_id"]: row for row in candidates(runtime, plan, "o3")}
    moved = edit(runtime, plan, "move", order_id="o3", engineer_id="e2", position=1)

    assert plan.routes == {"e1": ("o1", "o3"), "e2": ("o3", "o2", "o4")}
    assert [(rows[key]["feasible"], rows[key]["preview"]) for key in ("e1", "e2")] == [
        (True, {"e1": ["o1", "o3"]}),
        (True, {"e2": ["o2", "o3", "o4"]}),
    ]
    assert moved.version == plan.version + 1
    assert stored(runtime, plan.id).routes == {"e1": ("o1", "o3"), "e2": ("o2", "o3", "o4")}


def test_the_best_place_names_the_rule_that_leaves_no_room(runtime, plan):
    refused = edit(runtime, plan, "move", order_id="o1", engineer_id="e2")
    forced = edit(runtime, plan, "move", request_id="r2", order_id="o1", engineer_id="e2", position=2)

    assert reasons(refused) == ["kernel.violation.allowed"]
    assert [violation.message.key for violation in forced.violations] == ["kernel.violation.allowed"]
    assert stored(runtime, plan.id).version == plan.version


@pytest.mark.parametrize("args", [{}, {"order_id": "o3"}, {"order_id": "o3", "engineer_id": "e2", "position": -1}])
def test_a_malformed_edit_is_refused_with_a_reason(runtime, plan, args):
    assert reasons(edit(runtime, plan, "move", **args)) == ["manual-edit.args"]


@pytest.mark.parametrize("name", ["unassign", "pin", "unpin"])
def test_a_malformed_order_edit_asks_only_for_the_order(runtime, plan, name):
    refused = edit(runtime, plan, name, order_id="o3", engineer_id=None)

    assert reasons(refused) == ["manual-edit.args.order"]


def test_unknown_orders_and_engineers_are_named(runtime, plan):
    order = edit(runtime, plan, "move", order_id="o9", engineer_id="e2")
    engineer = edit(runtime, plan, "move", request_id="r2", order_id="o3", engineer_id="e9")

    assert reasons(order) + reasons(engineer) == ["manual-edit.order.unknown", "manual-edit.move.unknown-engineer"]


def test_a_move_to_the_same_place_keeps_the_version(runtime, plan):
    committed = edit(runtime, plan, "move", order_id="o3", engineer_id="e1")

    assert committed.version == plan.version and stored(runtime, plan.id) == plan


def view_of(runtime, plan):
    current = stored(runtime, plan.id)
    return open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, 0), current.params, current)


def card(runtime, plan, routes=None):
    view = view_of(runtime, plan)
    evaluation = view.evaluate(routes or stored(runtime, plan.id).routes)
    return {line.order_id: view.text(line.message) for line in view.explain(evaluation) if line.topic == "manual-edit"}


def test_a_removed_order_leaves_the_route_and_says_who_removed_it(runtime, plan):
    edit(runtime, plan, "unassign", order_id="o3")

    assert stored(runtime, plan.id).routes == {"e1": ("o1",), "e2": ("o2", "o4")}
    assert card(runtime, plan) == {"o3": "Снята с маршрута вручную диспетчером"}


def test_a_removed_order_moved_back_loses_the_removal_line(runtime, plan):
    edit(runtime, plan, "unassign", order_id="o3")
    edit(runtime, plan, "move", request_id="r2", order_id="o3", engineer_id="e1")

    assert stored(runtime, plan.id).routes == {"e1": ("o1", "o3"), "e2": ("o2", "o4")}
    assert card(runtime, plan, {"e1": ("o1",), "e2": ("o2", "o4")}) == {}


def test_a_removal_line_stays_with_the_plan_it_was_made_in(runtime, plan):
    edit(runtime, plan, "unassign", order_id="o3")
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=stored(runtime, plan.id).params, base_id=plan.id)
    child = day.commit(runtime, request, day.compute(runtime, request))

    assert card(runtime, child, {"e1": ("o1",), "e2": ("o2", "o4")}) == {}
    assert card(runtime, plan) == {"o3": "Снята с маршрута вручную диспетчером"}


def test_a_pinned_order_is_not_removed(runtime, plan):
    pin(runtime, order_id="o3")

    refused = edit(runtime, plan, "unassign", request_id="r2", order_id="o3")

    assert refused.reasons[0] == message("manual-edit", "unassign.pinned", order="o3")


def test_an_unpinned_order_can_be_removed(runtime, plan):
    pin(runtime, order_id="o3")
    pin(runtime, "unpin", request_id="d2", order_id="o3")

    removed = edit(runtime, plan, "unassign", request_id="r3", order_id="o3")

    assert removed.version == plan.version + 1 and pinned(runtime) == []


def test_a_pin_is_taken_while_the_plan_has_a_violation(runtime, plan):
    gone = Event(id="e1-off", at=470, kind="engineer-unavailable", data={"engineer_id": "e1"})
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.event", [Put(gone)], CLOCK)

    committed = pin(runtime, order_id="o3")

    assert isinstance(committed, Committed) and pinned(runtime) == ["o3"]


def test_a_pin_reaches_every_later_calculation_and_run_of_the_day(runtime, plan):
    pin(runtime, order_id="o3")

    fresh = computed(runtime)
    drops = {spec.id: spec.drop for spec in view_of(runtime, fresh).instance().orders}
    run = day.restart(runtime, DISPATCHER, DAY.id)

    assert fresh.id != plan.id and drops["o3"] == {"main": 1000, "pinned": 1}
    assert pinned(runtime, run.id) == ["o3"]


def test_a_pinned_order_outranks_every_other_price_in_the_next_calculation(runtime, plan):
    pin(runtime, order_id="o3")

    drops = {spec.id: spec.drop for spec in view_of(runtime, plan).instance().orders}

    assert drops["o3"] == {"main": 1000, "pinned": 1} and drops["o1"] == {"main": 1000}


def test_a_pinned_order_the_calculation_did_not_place_is_named(runtime, plan):
    pin(runtime, order_id="o3")

    lines = card(runtime, plan, {"e1": ("o1",), "e2": ("o2", "o4")})

    assert lines == {"o3": "Закреплённая заявка не поставлена в этом расчёте"}


def candidates(runtime, plan, order_id, **args):
    query = {"plan_id": plan.id, "order_id": order_id, **args}
    return commands.ask(runtime, "manual-edit.candidates", query, DISPATCHER)


def test_candidates_show_each_engineer_best_place_and_its_cost_cheapest_first(runtime, plan):
    rows = candidates(runtime, plan, "o3")

    assert rows == [
        {
            "engineer_id": "e2",
            "feasible": True,
            "reason": None,
            "position": 1,
            "arrive": 578,
            "start": 578,
            "added_m": 0,
            "removed_m": 2220,
            "shifted": [{"order_id": "o4", "before": 580, "after": 611}],
            "preview": {"e1": ["o1"], "e2": ["o2", "o3", "o4"]},
        },
        {
            "engineer_id": "e1",
            "feasible": True,
            "reason": None,
            "position": 1,
            "arrive": 578,
            "start": 578,
            "added_m": 2220,
            "removed_m": 2220,
            "shifted": [],
            "preview": {"e1": ["o1", "o3"]},
        },
    ]


def test_a_candidate_that_breaks_a_rule_carries_the_reason(runtime, plan):
    rows = {row["engineer_id"]: row for row in candidates(runtime, plan, "o1")}

    assert rows["e2"]["feasible"] is False and rows["e2"]["reason"]["key"] == "kernel.violation.allowed"
    assert rows["e1"]["feasible"] is True


def test_candidates_shift_only_the_starts_the_move_changes_after_a_delay(runtime, plan):
    late = Event(id="e1-late", at=500, kind="engineer-delayed", data={"engineer_id": "e1", "minutes": 60})
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.event", [Put(late)], CLOCK)

    rows = {row["engineer_id"]: row for row in candidates(runtime, plan, "o4", at=520)}

    assert rows["e1"]["preview"]["e1"] == ["o1", "o3", "o4"]
    assert rows["e1"]["shifted"] == [{"order_id": "o4", "before": 580, "after": 631}]


def test_candidates_probe_an_engineer_without_access_once(runtime, plan, monkeypatch):
    probes = []
    evaluate = RuntimeView.evaluate

    def spy(view, routes, *rest, **named):
        probes.append(routes)
        return evaluate(view, routes, *rest, **named)

    monkeypatch.setattr(RuntimeView, "evaluate", spy)

    rows = {row["engineer_id"]: row for row in candidates(runtime, plan, "o1")}

    assert rows["e2"]["reason"]["key"] == "kernel.violation.allowed"
    assert [routes["e2"] for routes in probes if "o1" in routes["e2"]] == [("o2", "o4", "o1")]


def test_candidates_at_the_cursor_see_started_visits(runtime, plan):
    rows = candidates(runtime, plan, "o1", at=560)

    assert {row["reason"]["key"] for row in rows} == {"manual-edit.move.frozen"}


def test_an_edit_of_a_stale_version_is_a_conflict(runtime, plan):
    edit(runtime, plan, "move", order_id="o3", engineer_id="e2")
    call = CommandCall(
        name="manual-edit.unassign",
        plan_id=plan.id,
        expected_version=plan.version,
        request_id="r2",
        args={"order_id": "o4"},
    )

    assert isinstance(commands.execute(runtime, call, DISPATCHER), Conflict)
    assert stored(runtime, plan.id).routes == {"e1": ("o1",), "e2": ("o2", "o3", "o4")}
