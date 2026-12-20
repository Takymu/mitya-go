import math
import sys
import types
from dataclasses import dataclass, replace
from functools import cache

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from planner.kernel import KERNEL
from planner.kernel.api import StartPoint
from planner.kernel.changes import REDO, UNDO, Actor, CommandCall, Conflict, Put, Reply
from planner.kernel.manifest import Manifest
from planner.kernel.messages import message
from planner.kernel.records import (
    Day,
    Engineer,
    Event,
    Order,
    Plan,
    Point,
    PositionFact,
    RecordType,
    StatusFact,
)
from planner.kernel.runtime import commands, day, http, loader
from planner.kernel.runtime.read import answer
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime, open_view
from planner.kernel.settings import Layer
from planner.kernel.terms import DropPrice, PairPrice
from planner.kernel.vocabulary import Solution, Supports, TravelMatrix

DAY = Day(id="d1", date="2026-10-19")
CLOCK = "2026-10-19T08:00:00+03:00"
DISPATCHER = Actor(kind="session", id="s1")
DEPOT = Point(55.75, 37.60)
SPEED_M_PER_MIN = 500
READY_AT = 540
PLUGINS = (
    "toy-start",
    "toy-travel",
    "toy-duration",
    "toy-coverage",
    "toy-engine",
    "toy-edit",
    "toy-review",
    "toy-emergency",
)
ORDERS = tuple(Order(id=f"o{index}", point=Point(55.75 + index / 100, 37.60)) for index in range(1, 5))
ENGINEERS = (Engineer(id="e1", name="Иванов", mode="car"), Engineer(id="e2", name="Петров", mode="car"))


def metres(a, b):
    return round(math.dist((a.lat * 111_000, a.lon * 63_000), (b.lat * 111_000, b.lon * 63_000)))


@dataclass(frozen=True)
class StraightLine:
    def matrix(self, points, view):
        distance = tuple(tuple(metres(a, b) for b in points) for a in points)
        minutes = tuple(tuple(math.ceil(value / SPEED_M_PER_MIN) for value in row) for row in distance)
        return TravelMatrix(time_min=minutes, distance_m=distance)

    def path(self, points, view):
        return None


@dataclass(frozen=True)
class Greedy:
    def solve(self, instance, progress, view):
        routes = sorted(spec.id for spec in instance.routes)
        given = {route: [] for route in routes}
        for index, order in enumerate(instance.orders):
            given[routes[index % len(routes)]].append(order.id)
        return Solution(instance_id=instance.id, routes={route: tuple(ids) for route, ids in given.items()})


def move(args, view):
    routes = {route: tuple(ids for ids in orders if ids != args["order"]) for route, orders in view.plan.routes.items()}
    routes[args["to"]] = (*routes[args["to"]], args["order"])
    return Reply(changes=(Put(replace(view.plan, routes=routes)),), result={"moved": args["order"]})


def mark(args, view):
    return [Put(StatusFact("e1", args["order"], args.get("status", "started"), args.get("at_s", 36000)))]


@dataclass(frozen=True)
class Review:
    id: str
    stars: int


def review(args, view):
    return [Put(Review(args["engineer"], args["stars"]))]


def routes_query(args, view):
    return {route: list(orders) for route, orders in (view.plan.routes if view.plan else {}).items()}


@dataclass(frozen=True)
class Stamp:
    id: str


SEEN = []


def gps_position(view):
    point = view.day.engineers["e2"].position
    return None if point is None else [point.lat, point.lon]


def remember_position(attempt, view):
    SEEN.append(gps_position(view))


def missing_binary(api):
    raise FileNotFoundError("engine binary")


def module(plugin_id, register, **fields):
    plugin = types.ModuleType(f"planner.plugins.{plugin_id.replace('-', '_')}")
    plugin.MANIFEST = Manifest(id=plugin_id, version="1.0.0", contract="1.0", **fields)
    plugin.register = register
    return plugin


TOYS = (
    module(
        "toy-start",
        lambda api: api.add("start-point", lambda engineer, view: StartPoint(DEPOT, ready_at=READY_AT)),
        provides=("start-point",),
    ),
    module("toy-travel", lambda api: api.add("travel-time", StraightLine(), key="car"), provides=("travel-time:car",)),
    module("toy-duration", lambda api: api.add("duration", lambda order, view: 30), provides=("duration",)),
    module(
        "toy-coverage",
        lambda api: api.add(
            "objective", lambda view, nodes: [DropPrice(order_id, "main", 1000) for order_id in nodes.order_node]
        ),
        uses=("drop-price",),
    ),
    module(
        "toy-engine",
        lambda api: api.add("engine", Greedy()),
        provides=("engine",),
        requires=("instance", "travel-time"),
        supports=Supports(features=frozenset({"order-window", "route-window", "drop-price"})),
    ),
    module(
        "toy-broken",
        missing_binary,
        provides=("engine",),
        supports=Supports(features=frozenset({"drop-price"})),
    ),
    module(
        "toy-rating",
        lambda api: api.add("objective", lambda view, nodes: [PairPrice("e1", "o1", "main", 5)]),
        uses=("pair-price",),
    ),
    module(
        "toy-edit",
        lambda api: (
            api.add("commands", move, key="move"),
            api.add("commands", mark, key="mark"),
            api.add("queries", routes_query, key="routes"),
        ),
    ),
    module(
        "toy-review",
        lambda api: (
            api.add("records", RecordType("toy-review.review", Review, scope="global")),
            api.add("commands", review, key="add"),
        ),
    ),
    module(
        "toy-emergency",
        lambda api: api.on("after:event", lambda moment, view: [Put(PositionFact("e1", 36000, DEPOT))]),
    ),
    module(
        "toy-stamp",
        lambda api: (
            api.add("records", RecordType("toy-stamp.stamp", Stamp, scope="day")),
            api.on("before:commit", lambda moment, view: [Put(Stamp("commit"))]),
        ),
    ),
    module(
        "toy-gps",
        lambda api: (
            api.on("after:event", lambda moment, view: [Put(PositionFact("e2", 37200, DEPOT))]),
            api.add("strategy", remember_position),
            api.add("queries", lambda args, view: gps_position(view), key="where"),
        ),
    ),
)


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    for plugin in TOYS:
        monkeypatch.setitem(sys.modules, plugin.__name__, plugin)
    deployer = Layer(name="deployer", plugins=PLUGINS)
    registry = cache(lambda plugins: loader.load(plugins, deployer, tmp_path / "data", tmp_path / "cache"))
    store = open_store(tmp_path / "store", registry((*PLUGINS, "toy-stamp")).record_types())
    store.apply(DAY.id, DISPATCHER, "kernel.import", [Put(DAY), *map(Put, ENGINEERS), *map(Put, ORDERS)], CLOCK)
    return Runtime(store=store, registry=registry, deployer=deployer, clock=lambda: CLOCK)


@pytest.fixture
def selected(runtime):
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=day.params_for(runtime, ()))
    plan = day.commit(runtime, request, day.compute(runtime, request))
    day.select(runtime, DISPATCHER, plan.id)
    return plan


def stored(runtime, plan_id):
    return runtime.store.records(DAY.id).get(Plan, plan_id)


def move_call(plan, request_id="r1", expected_version=None, to="e2"):
    version = plan.version if expected_version is None else expected_version
    args = {"order": "o1", "to": to}
    return CommandCall(name="toy-edit.move", plan_id=plan.id, expected_version=version, request_id=request_id, args=args)


def reversal(name, plan_id, version):
    return CommandCall(name=name, plan_id=plan_id, expected_version=version, request_id=f"{name}:{version}")


def test_loaded_plugins_are_enabled_and_the_view_folds_ready_at_into_the_route_window(runtime):
    params = day.params_for(runtime, ())
    view = open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, 0), params)

    instance = view.instance()

    assert all(status.enabled for status in runtime.registry(params.plugins).statuses.values())
    assert [spec.window.start for spec in instance.routes] == [READY_AT, READY_AT]
    assert {spec.id: spec.drop for spec in instance.orders}["o1"] == {"main": 1000}


def test_computed_plan_places_every_order_after_the_engineers_are_ready(runtime):
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=day.params_for(runtime, ()))

    outcome = day.compute(runtime, request)

    assert outcome.evaluation.unassigned == () and outcome.evaluation.violations == ()
    assert outcome.plan.routes == {"e1": ("o1", "o3"), "e2": ("o2", "o4")}
    assert min(route.visits[0].depart for route in outcome.evaluation.routes.values()) == READY_AT
    assert outcome.evaluation.cost == {"main": 0}


def test_a_plugin_that_failed_to_load_does_not_block_planning(runtime):
    params = day.params_for(runtime, (Layer(name="plan", plugins=(*PLUGINS, "toy-broken")),))
    statuses = runtime.registry(params.plugins).statuses

    outcome = day.compute(runtime, day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params))

    assert not statuses["toy-broken"].enabled and statuses["toy-broken"].reasons[0].key == "kernel.plugin.failed"
    assert outcome.plan.engine == "toy-engine@1.0.0" and outcome.evaluation.unassigned == ()
    assert outcome.plan.notes[0] == message(KERNEL, "plugin.failed", plugin="toy-broken")


def test_kernel_texts_render_the_select_branch(runtime):
    view = open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, 0), day.params_for(runtime, ()))
    limit = message(KERNEL, "engine.limit", engine="toy-engine", limit="routes", value=3, max=2)

    assert view.text(limit) == "Для движка toy-engine расчёт слишком велик: инженеров 3 при пределе 2"


def test_selected_plan_is_the_day_plan(runtime, selected):
    assert stored(runtime, selected.id).status == "selected"
    assert stored(runtime, selected.id).routes == {"e1": ("o1", "o3"), "e2": ("o2", "o4")}


def test_manual_move_commits_a_new_plan_version(runtime, selected):
    committed = commands.execute(runtime, move_call(selected), DISPATCHER)

    assert committed.version == selected.version + 1 and committed.result == {"moved": "o1"}
    assert stored(runtime, selected.id).routes == {"e1": ("o3",), "e2": ("o2", "o4", "o1")}


def test_stale_version_is_a_conflict(runtime, selected):
    commands.execute(runtime, move_call(selected), DISPATCHER)

    stale = commands.execute(runtime, move_call(selected, request_id="r2", to="e1"), DISPATCHER)

    assert isinstance(stale, Conflict) and stale.actual == selected.version + 1


def test_undo_restores_the_routes_and_redo_reapplies_them(runtime, selected):
    moved = commands.execute(runtime, move_call(selected), DISPATCHER)

    undone = commands.execute(runtime, reversal(UNDO, selected.id, moved.version), DISPATCHER)
    after_undo = stored(runtime, selected.id).routes
    redone = commands.execute(runtime, reversal(REDO, selected.id, undone.version), DISPATCHER)

    assert (undone.version, redone.version) == (moved.version + 1, moved.version + 2)
    assert after_undo == {"e1": ("o1", "o3"), "e2": ("o2", "o4")}
    assert stored(runtime, selected.id).routes == {"e1": ("o3",), "e2": ("o2", "o4", "o1")}


def test_replayed_request_id_returns_the_same_result(runtime, selected):
    first = commands.execute(runtime, move_call(selected), DISPATCHER)
    entries = len(runtime.store.journal(DAY.id))

    again = commands.execute(runtime, move_call(selected), DISPATCHER)

    assert again == first and len(runtime.store.journal(DAY.id)) == entries


def test_http_router_serves_commands_queries_plugins_and_dictionaries(runtime, selected):
    app = FastAPI()
    app.include_router(http.router(runtime, commands.operations(runtime)))
    client = TestClient(app, headers={"X-Session": "s1"})

    command = client.post("/api/commands", content=move_call(selected).model_dump_json())
    query = client.post("/api/queries/toy-edit.routes", json={"day_id": DAY.id})
    plugins = client.get("/api/plugins")
    words = client.get("/api/i18n/ru")

    assert command.status_code == 200 and command.json()["version"] == selected.version + 1
    assert query.json() == {"e1": ["o3"], "e2": ["o2", "o4", "o1"]}
    assert [row["manifest"]["id"] for row in plugins.json() if row["enabled"]] == list(PLUGINS)
    assert words.json()["kernel"]["conflict"].startswith("План {plan}")


def test_the_reply_of_a_command_survives_a_restart(runtime, selected, tmp_path):
    committed = commands.execute(runtime, move_call(selected), DISPATCHER)

    runtime.store.close()
    reopened = open_store(tmp_path / "store", runtime.registry(PLUGINS).record_types())

    assert reopened.reply("r1", DISPATCHER) == committed


def test_undo_without_the_plan_does_not_bypass_the_plan_checks(runtime, selected):
    commands.execute(runtime, move_call(selected), DISPATCHER)

    refused = commands.execute(runtime, CommandCall(name=UNDO, day_id=DAY.id, request_id="u1"), DISPATCHER)

    assert refused.reasons[0].key == "kernel.plan.other"
    assert stored(runtime, selected.id).routes == {"e1": ("o3",), "e2": ("o2", "o4", "o1")}


def test_a_mandatory_rule_the_engine_lacks_blocks_the_calculation_instead_of_dropping_the_rule(runtime):
    params = day.params_for(runtime, (Layer(name="plan", plugins=(*PLUGINS, "toy-rating")),))

    blocked = day.compute(runtime, day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params))

    assert blocked.reason == message(
        KERNEL, "engine.features", plugin="toy-rating", engine="toy-engine", features="pair-price"
    )


def mark_call(request_id="m1", **args):
    return CommandCall(name="toy-edit.mark", day_id=DAY.id, request_id=request_id, args={"order": "o1", **args})


def plan_request(runtime, params=None, **fields):
    return day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params or day.params_for(runtime, ()), **fields)


def test_a_command_without_a_plan_does_not_bump_the_plan_version(runtime, selected):
    committed = commands.execute(runtime, mark_call(), DISPATCHER)

    assert committed.version is None and stored(runtime, selected.id).version == selected.version


def test_a_fact_that_arrives_during_a_calculation_makes_its_commit_a_conflict(runtime):
    request = plan_request(runtime)
    outcome = day.compute(runtime, request)
    commands.execute(runtime, mark_call(), DISPATCHER)

    stale = day.commit(runtime, request, outcome)

    assert isinstance(stale, Conflict) and stale.reason.key == "kernel.basis.stale"
    assert runtime.store.records(DAY.id).all(Plan) == ()


def test_selecting_a_draft_computed_before_a_new_fact_is_a_conflict(runtime, selected):
    request = plan_request(runtime, base_id=selected.id)
    draft = day.commit(runtime, request, day.compute(runtime, request))
    commands.execute(runtime, mark_call(), DISPATCHER)

    stale = day.select(runtime, DISPATCHER, draft.id)

    assert isinstance(stale, Conflict) and stale.reason.key == "kernel.basis.stale"
    assert stored(runtime, draft.id).status == "draft" and stored(runtime, selected.id).status == "selected"


def test_an_event_preview_keeps_the_hook_facts_off_the_day_until_its_plan_is_selected(runtime, selected):
    delay = Event(id="late-e1", at=600, kind="engineer-delayed", data={"engineer_id": "e1", "minutes": 30})
    request = plan_request(runtime, base_id=selected.id, events=(delay,))

    preview = day.commit(runtime, request, day.compute(runtime, request))
    layer = runtime.store.layer(preview.id)
    facts_before_select = runtime.store.records(DAY.id).all(PositionFact)
    day.select(runtime, DISPATCHER, preview.id)

    assert runtime.store.records(DAY.id).get(Event, delay.id) == delay
    assert facts_before_select == ()
    assert runtime.store.records(DAY.id).all(PositionFact) == (PositionFact("e1", 36000, DEPOT),)

    undone = commands.execute(runtime, reversal(UNDO, preview.id, preview.version), DISPATCHER)

    assert isinstance(undone, commands.Committed)
    assert runtime.store.records(DAY.id).all(PositionFact) == ()
    assert runtime.store.layer(preview.id) == layer
    assert runtime.store.records(DAY.id, preview.id).all(PositionFact) == (PositionFact("e1", 36000, DEPOT),)

    redone = commands.execute(runtime, reversal(REDO, preview.id, undone.version), DISPATCHER)

    assert isinstance(redone, commands.Committed)
    assert runtime.store.layer(preview.id) == ()
    assert runtime.store.records(DAY.id).all(PositionFact) == (PositionFact("e1", 36000, DEPOT),)


def test_ctrl_z_does_not_undo_a_move_across_a_confirmed_visit(runtime, selected):
    moved = commands.execute(runtime, move_call(selected), DISPATCHER)
    commands.execute(runtime, mark_call(status="finished"), DISPATCHER)

    refused = commands.execute(runtime, reversal(UNDO, selected.id, moved.version), DISPATCHER)

    assert refused.reasons == (message(KERNEL, "undo.no-move"),)
    assert stored(runtime, selected.id).routes == {"e1": ("o3",), "e2": ("o2", "o4", "o1")}


def test_a_plan_records_its_provenance_and_its_schedules_survive_a_restart(runtime, selected, tmp_path):
    moved = commands.execute(runtime, move_call(selected), DISPATCHER)
    first = runtime.store.cached(selected.id, selected.version)
    second = runtime.store.cached(selected.id, moved.version)

    runtime.store.close()
    reopened = open_store(tmp_path / "store", runtime.registry(PLUGINS).record_types())
    plan = reopened.records(DAY.id).get(Plan, selected.id)

    assert (plan.engine, plan.seed, plan.time_limit_s, plan.basis) == ("toy-engine@1.0.0", 42, 20, 1)
    assert len(plan.instance_id) == 16
    assert first is not None and second is not None and second.routes["e2"].visits[-1].order_id == "o1"
    assert reopened.cached(selected.id, selected.version) == first
    assert reopened.cached(selected.id, moved.version) == second


def test_a_new_run_of_the_day_keeps_the_inputs_and_reviews_but_not_the_past(runtime, selected):
    rated = CommandCall(name="toy-review.add", day_id=DAY.id, request_id="v1", args={"engineer": "e1", "stars": 5})
    commands.execute(runtime, rated, DISPATCHER)
    commands.execute(runtime, mark_call(status="finished"), DISPATCHER)

    run = day.restart(runtime, DISPATCHER, DAY.id)
    fresh = runtime.store.records(run.id)
    early = Event(id="late-e2", at=500, kind="engineer-delayed", data={"engineer_id": "e2", "minutes": 10})
    request = day.PlanRequest(day_id=run.id, actor=DISPATCHER, params=selected.params, events=(early,))
    outcome = day.compute(runtime, request)

    assert run.id != DAY.id and (run.date, run.run_of) == (DAY.date, DAY.id)
    assert {order.id for order in fresh.all(Order)} == {order.id for order in ORDERS} and len(fresh.all(Engineer)) == 2
    assert [(plan.status, plan.routes) for plan in fresh.all(Plan)] == [("selected", selected.routes)]
    assert fresh.all(StatusFact) == ()
    assert fresh.get(Review, "e1") == Review("e1", 5)
    assert runtime.store.records(DAY.id).all(StatusFact) != ()
    assert outcome.evaluation.unassigned == () and all(len(orders) == 2 for orders in outcome.plan.routes.values())


def test_ctrl_z_right_after_select_reverses_the_acceptance(runtime, selected):
    shown = answer(runtime, DISPATCHER, "kernel.plan", {"day_id": DAY.id, "plan_id": selected.id})
    undone = commands.execute(runtime, reversal(UNDO, selected.id, selected.version), DISPATCHER)

    assert shown.undo.action == "kernel.select"
    assert isinstance(undone, commands.Committed)
    assert stored(runtime, selected.id).status == "draft"


def test_day_undo_reverses_the_first_acceptance_and_redo_accepts_it_again(runtime, selected):
    undone = commands.execute(runtime, CommandCall(name=UNDO, day_id=DAY.id, request_id="u1"), DISPATCHER)

    assert isinstance(undone, commands.Committed)
    assert stored(runtime, selected.id).status == "draft"
    assert answer(runtime, DISPATCHER, "kernel.plan", {"day_id": DAY.id}).plan is None

    redone = commands.execute(runtime, CommandCall(name=REDO, day_id=DAY.id, request_id="r1"), DISPATCHER)

    assert isinstance(redone, commands.Committed)
    assert stored(runtime, selected.id).status == "selected"
    assert answer(runtime, DISPATCHER, "kernel.plan", {"day_id": DAY.id}).plan.id == selected.id


def test_day_undo_restores_the_previous_accepted_plan_and_keeps_exactly_one(runtime, selected):
    request = plan_request(runtime, base_id=selected.id)
    draft = day.commit(runtime, request, day.compute(runtime, request))
    day.select(runtime, DISPATCHER, draft.id)

    undone = commands.execute(runtime, CommandCall(name=UNDO, day_id=DAY.id, request_id="u1"), DISPATCHER)

    assert isinstance(undone, commands.Committed)
    assert stored(runtime, selected.id).status == "selected"
    assert stored(runtime, draft.id).status == "draft"
    assert sum(plan.status == "selected" for plan in runtime.store.records(DAY.id).all(Plan)) == 1

    redone = commands.execute(runtime, CommandCall(name=REDO, day_id=DAY.id, request_id="r1"), DISPATCHER)

    assert isinstance(redone, commands.Committed)
    assert stored(runtime, selected.id).status == "draft"
    assert stored(runtime, draft.id).status == "selected"
    assert sum(plan.status == "selected" for plan in runtime.store.records(DAY.id).all(Plan)) == 1


def test_acceptance_undo_restores_the_draft_layer_for_reacceptance(runtime):
    params = day.params_for(runtime, (Layer(name="plan", plugins=(*PLUGINS, "toy-stamp")),))
    request = plan_request(runtime, params=params)
    draft = day.commit(runtime, request, day.compute(runtime, request))
    layer = runtime.store.layer(draft.id)
    day.select(runtime, DISPATCHER, draft.id)

    undone = commands.execute(runtime, reversal(UNDO, draft.id, draft.version), DISPATCHER)

    assert isinstance(undone, commands.Committed)
    assert runtime.store.records(DAY.id).get(Stamp, "commit") is None
    assert runtime.store.layer(draft.id) == layer
    assert runtime.store.records(DAY.id, draft.id).get(Stamp, "commit") == Stamp("commit")

    reaccepted = day.select(runtime, DISPATCHER, draft.id)

    assert not isinstance(reaccepted, (Conflict, commands.Block))
    assert runtime.store.layer(draft.id) == ()
    assert runtime.store.records(DAY.id).get(Stamp, "commit") == Stamp("commit")


def test_manual_edit_undo_precedes_acceptance_undo_and_never_crosses_a_field_fact(runtime, selected):
    request = plan_request(runtime, base_id=selected.id)
    draft = day.commit(runtime, request, day.compute(runtime, request))
    day.select(runtime, DISPATCHER, draft.id)
    moved = commands.execute(runtime, move_call(draft), DISPATCHER)

    undone_move = commands.execute(runtime, reversal(UNDO, draft.id, moved.version), DISPATCHER)
    shown = answer(runtime, DISPATCHER, "kernel.plan", {"day_id": DAY.id, "plan_id": draft.id})

    assert shown.undo.action == "kernel.select"
    assert stored(runtime, draft.id).status == "selected"
    undone_acceptance = commands.execute(runtime, reversal(UNDO, draft.id, undone_move.version), DISPATCHER)
    assert isinstance(undone_acceptance, commands.Committed)
    assert stored(runtime, selected.id).status == "selected"
    assert stored(runtime, draft.id).status == "draft"

    redone = commands.execute(runtime, reversal(REDO, draft.id, undone_acceptance.version), DISPATCHER)
    assert isinstance(redone, commands.Committed)
    runtime.store.apply(DAY.id, day.KERNEL_ACTOR, "kernel.facts", [Put(StatusFact("e1", "o1", "started", 36000))], CLOCK)
    shown = answer(runtime, DISPATCHER, "kernel.plan", {"day_id": DAY.id, "plan_id": draft.id})
    refused = commands.execute(runtime, reversal(UNDO, draft.id, stored(runtime, draft.id).version), DISPATCHER)
    day_refused = commands.execute(runtime, CommandCall(name=UNDO, day_id=DAY.id, request_id="day-undo"), DISPATCHER)

    assert shown.undo is None
    assert refused.reasons == day_refused.reasons == (message(KERNEL, "undo.no-move"),)
    assert stored(runtime, draft.id).status == "selected"


def test_the_first_undo_in_a_new_run_does_not_wipe_the_run(runtime, selected):
    run = day.restart(runtime, DISPATCHER, DAY.id)

    refused = commands.execute(runtime, CommandCall(name=UNDO, day_id=run.id, request_id="u1"), DISPATCHER)

    assert refused.reasons == (message(KERNEL, "undo.no-move"),)
    assert len(runtime.store.records(run.id).all(Order)) == len(ORDERS)
    assert run.id in {item.id for item in runtime.store.days()}


def test_variants_whose_before_commit_hook_writes_a_record_are_all_kept_and_selectable(runtime):
    params = day.params_for(runtime, (Layer(name="plan", plugins=(*PLUGINS, "toy-stamp")),))
    kernel = {**params.settings[KERNEL], "time_limit_s": 5}
    quick = params.model_copy(update={"settings": {**params.settings, KERNEL: kernel}})

    plans = day.variants(runtime, plan_request(runtime, params=params), (params, quick))
    chosen = day.select(runtime, DISPATCHER, plans[1].id)

    assert len(plans) == 2 and not isinstance(chosen, Conflict)
    assert runtime.store.records(DAY.id).get(Stamp, "commit") == Stamp("commit")


@pytest.mark.parametrize("matching", [True, False])
def test_sibling_acceptance_allows_identical_draft_layers_and_rejects_different_layers(runtime, matching):
    params = day.params_for(runtime, (Layer(name="plan", plugins=(*PLUGINS, "toy-stamp")),))
    first, sibling = day.variants(runtime, plan_request(runtime, params=params), (params, params))
    if not matching:
        runtime.store.set_layer(sibling.id, (Put(Stamp("different")),))
    day.select(runtime, DISPATCHER, first.id)

    chosen = day.select(runtime, DISPATCHER, sibling.id)

    if matching:
        assert not isinstance(chosen, Conflict)
        assert stored(runtime, sibling.id).status == "selected"
        assert stored(runtime, first.id).status == "draft"
    else:
        assert isinstance(chosen, Conflict) and chosen.reason.key == "kernel.basis.stale"
        assert stored(runtime, first.id).status == "selected"
        assert stored(runtime, sibling.id).status == "draft"


def test_sibling_acceptance_after_undo_keeps_later_field_facts_as_a_stale_basis(runtime):
    params = day.params_for(runtime, (Layer(name="plan", plugins=(*PLUGINS, "toy-stamp")),))
    first, sibling = day.variants(runtime, plan_request(runtime, params=params), (params, params))
    day.select(runtime, DISPATCHER, first.id)
    undone = commands.execute(runtime, reversal(UNDO, first.id, first.version), DISPATCHER)

    chosen = day.select(runtime, DISPATCHER, sibling.id)

    assert isinstance(undone, commands.Committed)
    assert not isinstance(chosen, Conflict)
    assert stored(runtime, sibling.id).status == "selected"

    undone_sibling = commands.execute(
        runtime, CommandCall(name=UNDO, plan_id=sibling.id, expected_version=sibling.version, request_id="undo-sibling"),
        DISPATCHER,
    )
    assert isinstance(undone_sibling, commands.Committed)
    runtime.store.apply(DAY.id, day.KERNEL_ACTOR, "kernel.facts", [Put(StatusFact("e1", "o1", "started", 36000))], CLOCK)
    stale = day.select(runtime, DISPATCHER, first.id)

    assert isinstance(stale, Conflict) and stale.reason.key == "kernel.basis.stale"


def test_a_draft_edited_with_a_plugin_record_can_still_be_selected(runtime, selected):
    request = plan_request(runtime, base_id=selected.id)
    draft = day.commit(runtime, request, day.compute(runtime, request))
    rated = CommandCall(
        name="toy-review.add",
        plan_id=draft.id,
        expected_version=draft.version,
        request_id="v1",
        args={"engineer": "e1", "stars": 5},
    )
    commands.execute(runtime, rated, DISPATCHER)

    chosen = day.select(runtime, DISPATCHER, draft.id)

    assert not isinstance(chosen, Conflict) and stored(runtime, draft.id).status == "selected"


def test_a_position_ping_does_not_make_a_draft_stale(runtime, selected):
    request = plan_request(runtime, base_id=selected.id)
    draft = day.commit(runtime, request, day.compute(runtime, request))
    ping = Put(PositionFact("e2", 36000, DEPOT))
    runtime.store.apply(DAY.id, day.KERNEL_ACTOR, "kernel.facts", (ping,), CLOCK)

    chosen = day.select(runtime, DISPATCHER, draft.id)

    assert not isinstance(chosen, Conflict) and stored(runtime, draft.id).status == "selected"


def test_a_child_of_an_event_preview_and_its_commands_see_the_preview_facts(runtime, selected):
    params = day.params_for(runtime, (Layer(name="plan", plugins=(*PLUGINS, "toy-gps")),))
    delay = Event(id="late-e1", at=600, kind="engineer-delayed", data={"engineer_id": "e1", "minutes": 30})
    request = plan_request(runtime, params=params, base_id=selected.id, events=(delay,))
    preview = day.commit(runtime, request, day.compute(runtime, request))
    SEEN.clear()

    day.compute(runtime, plan_request(runtime, params=params, base_id=preview.id, at_s=37500))
    asked = commands.ask(runtime, "toy-gps.where", {"plan_id": preview.id, "at": 625}, DISPATCHER)

    assert SEEN == [[DEPOT.lat, DEPOT.lon]]
    assert asked == [DEPOT.lat, DEPOT.lon]
