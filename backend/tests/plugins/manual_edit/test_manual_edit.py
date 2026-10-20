import sys
from dataclasses import dataclass
from functools import cache

import pytest
from planner.kernel.changes import UNDO, Actor, CommandCall, Committed, Conflict, Put
from planner.kernel.messages import message
from planner.kernel.records import Event, Order, Plan, Point
from planner.kernel.runtime import commands, day, loader
from planner.kernel.runtime.read import answer
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime, open_view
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
URGENT_SYNC = module(
    "toy-urgent-sync",
    lambda api: api.add("constraints", lambda view, nodes: [SyncVisit("o5", 600)]),
    uses=("sync-visit",),
)
CREWS = module(
    "toy-crews",
    lambda api: api.add("engine", TwoCrews()),
    provides=("engine",),
    requires=("instance", "travel-time"),
    supports=Supports(features=frozenset({"order-window", "route-window", "drop-price", "sync-visit", "allowed"})),
)


def opened(tmp_path, monkeypatch, plugins):
    for plugin in (*TOYS, RULES, ENGINE, SYNC, URGENT_SYNC, CREWS):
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


def test_move_candidates_come_only_from_reachability(runtime):
    registry = runtime.registry(PLUGINS)

    assert not registry.statuses["manual-edit"].manifest.queries
    assert [item.name for item in registry.points.get("queries", ()) if item.plugin_id == "manual-edit"] == []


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

    refused = edit(runtime, plan, "move", order_id="o3", engineer_id="e2")

    assert reasons(refused) == []
    assert [(item.message.key, item.order_id) for item in refused.violations] == [("kernel.violation.allowed", "o1")]


def test_a_two_crew_order_moves_one_crew_and_keeps_the_other(tmp_path, monkeypatch):
    runtime = opened(tmp_path, monkeypatch, (*PLUGINS[:4], "toy-sync", "toy-crews", "manual-edit"))
    plan = computed(runtime)

    moved = edit(runtime, plan, "move", order_id="o3", engineer_id="e2", position=1)

    assert plan.routes == {"e1": ("o1", "o3"), "e2": ("o3", "o2", "o4")}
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


@dataclass(frozen=True)
class FullDay:
    routes: tuple[tuple[str, tuple[str, ...]], ...]

    def solve(self, instance, progress, view):
        given = {spec.id for spec in instance.orders}
        return Solution(instance_id=instance.id, routes={key: tuple(i for i in ids if i in given) for key, ids in self.routes})


def full(routes):
    return module(
        "toy-full",
        lambda api: api.add("engine", FullDay(tuple(routes.items()))),
        provides=("engine",),
        requires=("instance", "travel-time"),
        supports=Supports(features=frozenset({"order-window", "route-window", "drop-price", "allowed", "sync-visit"})),
    )


def replanned(runtime, monkeypatch, plan, routes=None, plugins=PLUGINS[:5]):
    engine = full(routes or {"e1": ("o1", "o5"), "e2": ("o2", "o4")})
    monkeypatch.setitem(sys.modules, engine.__name__, engine)
    params = day.params_for(runtime, (Layer(name="plan", plugins=(*plugins, "toy-full", "manual-edit")),))
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params, base_id=plan.id)
    child = day.commit(runtime, request, day.compute(runtime, request))
    view = answer(runtime, DISPATCHER, "kernel.plan", {"day_id": DAY.id, "plan_id": child.id})
    found = answer(runtime, DISPATCHER, "kernel.card", {"day_id": DAY.id, "plan_id": child.id, "order_id": "o3"})
    lines = [line.message for line in found.explanations if line.topic == "manual-edit"]
    return view, lines


def test_unplaced_pin_names_the_emergency_that_took_its_place(runtime, plan, monkeypatch):
    pin(runtime, order_id="o3")
    emergency = Order(id="o5", point=Point(55.80, 37.60), fields={"priority": "urgent"})
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.import", [Put(emergency)], CLOCK)

    view, lines = replanned(runtime, monkeypatch, plan)

    assert view.plan.routes == {"e1": ("o1", "o5"), "e2": ("o2", "o4")} and view.violations == ()
    assert lines == [message("manual-edit", "pin.not-placed"), message("manual-edit", "pin.emergency", order="o5")]


def test_unplaced_pin_without_an_emergency_names_no_one(runtime, plan, monkeypatch):
    pin(runtime, order_id="o3")

    view, lines = replanned(runtime, monkeypatch, plan)

    assert view.plan.routes == {"e1": ("o1",), "e2": ("o2", "o4")} and view.violations == ()
    assert lines == [message("manual-edit", "pin.not-placed")]


def test_an_emergency_on_another_engineer_did_not_take_the_pinned_place(runtime, plan, monkeypatch):
    pin(runtime, order_id="o3")
    emergency = Order(id="o5", point=Point(55.80, 37.60), fields={"priority": "urgent"})
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.import", [Put(emergency)], CLOCK)

    view, lines = replanned(runtime, monkeypatch, plan, {"e1": ("o1",), "e2": ("o2", "o4", "o5")})

    assert view.plan.routes == {"e1": ("o1",), "e2": ("o2", "o4", "o5")} and view.violations == ()
    assert lines == [message("manual-edit", "pin.not-placed")]


def test_a_two_crew_emergency_in_both_places_of_a_two_crew_pin_is_named_once(tmp_path, monkeypatch):
    runtime = opened(tmp_path, monkeypatch, (*PLUGINS[:4], "toy-sync", "toy-crews", "manual-edit"))
    plan = computed(runtime)
    pin(runtime, order_id="o3")
    emergency = Order(id="o5", point=Point(55.80, 37.60), fields={"priority": "urgent"})
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.import", [Put(emergency)], CLOCK)

    routes = {"e1": ("o1", "o5"), "e2": ("o5", "o2", "o4")}
    view, lines = replanned(runtime, monkeypatch, plan, routes, (*PLUGINS[:4], "toy-urgent-sync"))

    assert plan.routes == {"e1": ("o1", "o3"), "e2": ("o3", "o2", "o4")}
    assert view.plan.routes == routes and view.violations == ()
    assert lines == [message("manual-edit", "pin.not-placed"), message("manual-edit", "pin.emergency", order="o5")]


def test_an_emergency_that_stood_beside_the_pin_in_the_parent_did_not_take_its_place(runtime, plan, monkeypatch):
    pin(runtime, order_id="o3")
    standing = Order(id="o1", point=Point(55.76, 37.60), fields={"priority": "urgent"})
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.import", [Put(standing)], CLOCK)

    view, lines = replanned(runtime, monkeypatch, plan)

    assert plan.routes["e1"] == ("o1", "o3")
    assert view.plan.routes == {"e1": ("o1",), "e2": ("o2", "o4")} and view.violations == ()
    assert lines == [message("manual-edit", "pin.not-placed")]
