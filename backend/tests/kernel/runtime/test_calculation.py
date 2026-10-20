import sys
from dataclasses import replace
from functools import cache

import pytest

from planner.kernel.changes import CommandCall, Put
from planner.kernel.evaluation import Metric
from planner.kernel.messages import message
from planner.kernel.records import Engineer, Event, Order, Plan, Point, PositionFact, StatusFact
from planner.kernel.runtime import commands, day, loader
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime, open_view
from planner.kernel.settings import Layer
from tests.kernel.runtime.test_end_to_end import (
    CLOCK,
    DAY,
    DISPATCHER,
    ENGINEERS,
    ORDERS,
    PLUGINS,
    SEEN as POSITIONS,
    TOYS,
    DEPOT,
    StraightLine,
    module,
)

ROUTES = {"e1": ("o1", "o2"), "e2": ("o3", "o4")}


def probing(attempt, view):
    for _ in range(10):
        view.evaluate(ROUTES)
    return attempt()


PROBE = module("toy-probe", lambda api: api.add("strategy", probing))
SEEN = message("toy-note", "seen", count=1)
OTHER = message("toy-note", "seen", count=2)


def noting(attempt, view):
    for note in (SEEN, SEEN, OTHER, SEEN):
        view.note(note)
    return attempt()


NOTE = module("toy-note", lambda api: api.add("strategy", noting))
HALF = message("toy-progress", "half")


def reporting(attempt, view):
    view.report(0.5, HALF)
    return attempt()


PROGRESS = module("toy-progress", lambda api: api.add("strategy", reporting))
SOS = Order(id="sos", point=Point(55.79, 37.60))


def urgent(moment, view):
    return [Put(SOS)] if moment.event.kind == "toy-urgent.call" else None


URGENT = module("toy-urgent", lambda api: api.on("after:event", urgent))


def replanning(evaluation, view):
    return [Metric("toy-mode.replanning", int(view.replanning), message("toy-mode", "replanning"))]


MODE = module("toy-mode", lambda api: api.add("metrics", replanning))


def moved_orders(evaluation, view):
    label = message("toy-stability", "moved")
    if view.plan is None:
        return [Metric("toy-stability.moved", -1, label)]
    before = {order: engineer for engineer, orders in view.plan.routes.items() for order in orders}
    after = {visit.order_id: engineer for engineer, route in evaluation.routes.items() for visit in route.visits}
    return [
        Metric("toy-stability.moved", sum(before.get(order) != engineer for order, engineer in after.items()), label)
    ]


STABILITY = module("toy-stability", lambda api: api.add("metrics", moved_orders))


@pytest.fixture
def asked(monkeypatch):
    calls = []
    matrix = StraightLine.matrix
    monkeypatch.setattr(
        StraightLine, "matrix", lambda self, points, view: calls.append(points) or matrix(self, points, view)
    )
    return calls


def make_runtime(root, monkeypatch, plugins):
    for plugin in (*TOYS, PROBE, NOTE, STABILITY, PROGRESS, URGENT, MODE):
        monkeypatch.setitem(sys.modules, plugin.__name__, plugin)
    deployer = Layer(name="deployer", plugins=plugins)
    registry = cache(lambda names: loader.load(names, deployer, root / "data", root / "cache"))
    store = open_store(root / "store", registry(plugins).record_types())
    store.apply(DAY.id, DISPATCHER, "kernel.import", [Put(DAY), *map(Put, ENGINEERS), *map(Put, ORDERS)], CLOCK)
    return Runtime(store=store, registry=registry, deployer=deployer, clock=lambda: CLOCK)


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    return make_runtime(tmp_path, monkeypatch, PLUGINS)


def request(runtime, **fields):
    return day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=day.params_for(runtime, ()), **fields)


def test_one_calculation_asks_for_the_travel_matrix_once_however_often_plugins_evaluate(tmp_path, monkeypatch, asked):
    runtime = make_runtime(tmp_path, monkeypatch, (*PLUGINS, "toy-probe"))

    outcome = day.compute(runtime, request(runtime))

    assert outcome.evaluation.unassigned == ()
    assert len(asked) == 1


def morning_view(runtime):
    return open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, 0), day.params_for(runtime, ()))


CLONE = Engineer(id="e3", name="Сидоров", mode="car")


@pytest.mark.parametrize(
    "changed",
    [
        lambda view, runtime: replace(view, changes=(Put(CLONE),)),
        lambda view, runtime: replace(view, day=replace(view.day, basis=view.day.basis - 1)),
        lambda view, runtime: replace(view, params=view.params.model_copy(update={"settings": {}})),
        lambda view, runtime: replace(view, registry=runtime.registry(PLUGINS[:-1])),
    ],
    ids=["records", "basis", "params", "plugins"],
)
def test_an_evaluation_on_other_records_basis_params_or_plugins_is_built_afresh(runtime, asked, changed):
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.facts", (), CLOCK)
    view = morning_view(runtime)

    view.evaluate(ROUTES)
    view.evaluate(ROUTES)
    changed(view, runtime).evaluate(ROUTES)

    assert len(asked) == 2


def test_an_evaluation_with_draft_changes_sees_them_and_leaves_the_view_as_it_was(runtime, asked):
    view = morning_view(runtime)

    with_clone = view.evaluate({**ROUTES, "e3": ()}, [Put(CLONE)])
    without = view.evaluate(ROUTES)

    assert "e3" in with_clone.routes and "e3" not in without.routes
    assert len(asked) == 2


def test_a_plugin_that_changes_the_instance_does_not_reach_the_next_evaluation(runtime):
    view = morning_view(runtime)

    view.instance().travel.clear()

    assert view.evaluate(ROUTES).routes["e1"].distance_m > 0


def test_a_note_given_many_times_appears_once_in_the_plan(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, (*PLUGINS, "toy-note"))

    outcome = day.compute(runtime, request(runtime))

    assert outcome.plan.notes == (SEEN, OTHER)


def moved(evaluation):
    return next(metric.value for metric in evaluation.metrics if metric.key == "toy-stability.moved")


def stored(runtime, plan_id):
    return runtime.store.records(DAY.id).get(Plan, plan_id)


def move(runtime, plan_id, order, to, request_id):
    plan = stored(runtime, plan_id)
    call = CommandCall(
        name="toy-edit.move",
        plan_id=plan_id,
        expected_version=plan.version,
        request_id=request_id,
        args={"order": order, "to": to},
    )
    return commands.execute(runtime, call, DISPATCHER)


def computed(runtime, params=None, **fields):
    given = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params or day.params_for(runtime, ()), **fields)
    return day.commit(runtime, given, day.compute(runtime, given))


def reevaluated(runtime, plan):
    state = day.state_at(runtime, DAY.id, plan.planned_from * 60, plan_id=plan.id)
    return open_view(runtime, DISPATCHER, state, plan.params, plan).evaluate(plan.routes)


def test_a_stored_plan_is_priced_against_its_base_as_it_was_when_the_plan_was_computed(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, (*PLUGINS, "toy-stability"))
    base = computed(runtime)
    day.select(runtime, DISPATCHER, base.id)
    move(runtime, base.id, "o1", "e2", "r1")
    child = computed(runtime, base_id=base.id)
    move(runtime, base.id, "o2", "e1", "r2")

    move(runtime, child.id, "o3", "e1", "r3")

    assert moved(runtime.store.cached(child.id, 1)) == 1
    assert moved(reevaluated(runtime, stored(runtime, child.id))) == 1
    assert moved(runtime.store.cached(child.id, 2)) == 1


def test_a_plan_from_scratch_is_priced_against_no_plan_and_sees_the_facts_of_its_base(tmp_path, monkeypatch):
    plugins = (*PLUGINS, "toy-stability", "toy-gps")
    runtime = make_runtime(tmp_path, monkeypatch, plugins)
    selected = computed(runtime)
    day.select(runtime, DISPATCHER, selected.id)
    delay = Event(id="late-e1", at=600, kind="engineer-delayed", data={"engineer_id": "e1", "minutes": 30})
    preview = computed(runtime, base_id=selected.id, events=(delay,))
    fresh = day.params_for(runtime, (Layer(name="plan", plugins=plugins, settings={"kernel": {"from_scratch": True}}),))
    POSITIONS.clear()

    child = computed(runtime, fresh, base_id=preview.id, at_s=37500)

    assert POSITIONS == [[DEPOT.lat, DEPOT.lon]]
    assert child.parent_id == preview.id
    assert moved(runtime.store.cached(child.id, 1)) == -1
    assert moved(reevaluated(runtime, child)) == -1


def test_a_new_plan_carries_the_kernel_defaults_without_the_deployer_keys(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, PLUGINS)
    runtime = replace(runtime, deployer=runtime.deployer.model_copy(update={"settings": {"kernel": {"seed": 7}}}))

    params = day.params_for(runtime, ())

    assert params.settings["kernel"] == {
        "engine": None,
        "from_scratch": False,
        "time_limit_s": 20,
        "no_improve_s": 6,
        "seed": 7,
    }


def test_draft_facts_and_orders_reach_the_day_state_of_their_evaluation(runtime):
    selected = computed(runtime)
    day.select(runtime, DISPATCHER, selected.id)
    on_the_way = day.state_at(runtime, DAY.id, 541 * 60)
    view = open_view(runtime, DISPATCHER, on_the_way, selected.params)
    turned = (
        Put(StatusFact("e1", "o1", "interrupted", 541 * 60, "toy")),
        Put(PositionFact("e1", 541 * 60, DEPOT)),
        Put(Order(id="o9", point=Point(55.80, 37.60))),
    )

    evaluation = view.evaluate({"e1": ("o9", "o3"), "e2": ("o2", "o4")}, turned)

    assert [visit.order_id for visit in on_the_way.engineers["e1"].done] == ["o1"]
    assert evaluation.violations == ()
    assert evaluation.routes["e1"].visits[0].order_id == "o9"
    assert evaluation.routes["e1"].visits[0].depart == 541
    assert evaluation.unassigned == ("o1",)
    assert view.evaluate(selected.routes).violations == ()


def test_a_calculation_passes_the_progress_of_its_plugins_to_the_caller(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, (*PLUGINS, "toy-progress"))
    reports = []

    day.compute(runtime, request(runtime), None, lambda fraction, note: reports.append((fraction, note)))
    plans = day.variants(runtime, request(runtime), (request(runtime).params,) * 2, lambda *step: reports.append(step))

    assert len(plans) == 2
    assert reports == [(0.5, HALF), (0.25, HALF), (0.75, HALF)]


def test_a_new_run_of_the_day_leaves_out_the_orders_that_events_brought(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, (*PLUGINS, "toy-urgent"))
    selected = computed(runtime)
    day.select(runtime, DISPATCHER, selected.id)
    call = Event(id="call", at=600, kind="toy-urgent.call", data={})
    preview = computed(runtime, base_id=selected.id, events=(call,))
    day.select(runtime, DISPATCHER, preview.id)

    run = day.restart(runtime, DISPATCHER, DAY.id)

    assert runtime.store.records(DAY.id).get(Order, "sos") == SOS
    assert {order.id for order in runtime.store.records(run.id).all(Order)} == {order.id for order in ORDERS}


def replanned(evaluation):
    return next(metric.value for metric in evaluation.metrics if metric.key == "toy-mode.replanning")


def test_every_view_of_a_plan_from_events_sees_a_replanning(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, (*PLUGINS, "toy-mode"))
    selected = computed(runtime)
    day.select(runtime, DISPATCHER, selected.id)
    delay = Event(id="late-e1", at=600, kind="engineer-delayed", data={"engineer_id": "e1", "minutes": 30})
    preview = computed(runtime, base_id=selected.id, events=(delay,))

    move(runtime, preview.id, "o4", "e2", "r1")

    assert replanned(runtime.store.cached(selected.id, 1)) == 0
    assert replanned(runtime.store.cached(preview.id, 1)) == 1
    assert replanned(reevaluated(runtime, preview)) == 1
    assert replanned(runtime.store.cached(preview.id, 2)) == 1
