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
from planner.kernel.records import Day, Engineer, Order, Plan, Point
from planner.kernel.runtime import commands, day, http, loader
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime, open_view
from planner.kernel.settings import Layer
from planner.kernel.terms import DropPrice
from planner.kernel.vocabulary import Solution, Supports, TravelMatrix

DAY = Day(id="d1", date="2026-10-19")
CLOCK = "2026-10-19T08:00:00+03:00"
DISPATCHER = Actor(kind="session", id="s1")
DEPOT = Point(55.75, 37.60)
SPEED_M_PER_MIN = 500
READY_AT = 540
PLUGINS = ("toy-start", "toy-travel", "toy-duration", "toy-coverage", "toy-engine", "toy-edit")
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


def routes_query(args, view):
    return {route: list(orders) for route, orders in (view.plan.routes if view.plan else {}).items()}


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
        "toy-edit",
        lambda api: (api.add("commands", move, key="move"), api.add("queries", routes_query, key="routes")),
    ),
)


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    for plugin in TOYS:
        monkeypatch.setitem(sys.modules, plugin.__name__, plugin)
    deployer = Layer(name="deployer", plugins=PLUGINS)
    registry = cache(lambda plugins: loader.load(plugins, deployer, tmp_path / "data", tmp_path / "cache"))
    store = open_store(tmp_path / "store", registry(PLUGINS).record_types())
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

    reopened = open_store(tmp_path / "store", runtime.registry(PLUGINS).record_types())

    assert reopened.reply("r1", DISPATCHER) == committed


def test_undo_without_the_plan_does_not_bypass_the_plan_checks(runtime, selected):
    commands.execute(runtime, move_call(selected), DISPATCHER)

    refused = commands.execute(runtime, CommandCall(name=UNDO, day_id=DAY.id, request_id="u1"), DISPATCHER)

    assert refused.reasons[0].key == "kernel.plan.other"
    assert stored(runtime, selected.id).routes == {"e1": ("o3",), "e2": ("o2", "o4", "o1")}
