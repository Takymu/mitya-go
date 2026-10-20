import math
import sys
import types
from dataclasses import dataclass
from functools import cache

import pytest

from planner.kernel.api import StartPoint
from planner.kernel.changes import Actor, Put
from planner.kernel.manifest import Manifest
from planner.kernel.records import Day, Engineer, Order, Point
from planner.kernel.runtime import day, loader
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime, open_view
from planner.kernel.settings import Layer
from planner.kernel.terms import Break, DistancePrice, DropPrice, OrderWindow
from planner.kernel.vocabulary import TravelMatrix

DAY = Day(id="d1", date="2026-10-19")
CLOCK = "2026-10-19T08:00:00+03:00"
DISPATCHER = Actor(kind="session", id="s1")
DEPOT = Point(55.75, 37.60)
READY_AT = 540
PLUGINS = ("toy-start", "toy-travel", "toy-duration", "toy-rules", "engine-ortools")
ORDERS = tuple(Order(id=f"o{index:02}", point=Point(55.75 + index / 100, 37.60)) for index in range(1, 13))
ENGINEERS = (Engineer(id="e1", name="Иванов", mode="car"), Engineer(id="e2", name="Петров", mode="car"))


def metres(a, b):
    return round(math.dist((a.lat * 111_000, a.lon * 63_000), (b.lat * 111_000, b.lon * 63_000)))


@dataclass(frozen=True)
class StraightLine:
    def matrix(self, points, view):
        distance = tuple(tuple(metres(a, b) for b in points) for a in points)
        return TravelMatrix(time_min=tuple(tuple(math.ceil(v / 500) for v in row) for row in distance), distance_m=distance)

    def path(self, points, view):
        return None


def constraints(view, nodes):
    yield OrderWindow("o01", 600, 660)
    yield from (Break(engineer.id, 720, 780, 45) for engineer in ENGINEERS)


def objective(view, nodes):
    yield DistancePrice("main", 1)
    yield from (DropPrice(order_id, "main", 1_000_000) for order_id in nodes.order_node)


def rules(api):
    api.add("constraints", constraints)
    api.add("objective", objective)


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
    module("toy-rules", rules, uses=("order-window", "break", "drop-price", "distance-price")),
)


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    for plugin in TOYS:
        monkeypatch.setitem(sys.modules, plugin.__name__, plugin)
    deployer = Layer(name="deployer", plugins=PLUGINS, settings={"kernel": {"time_limit_s": 3, "no_improve_s": 1}})
    registry = cache(lambda plugins: loader.load(plugins, deployer, tmp_path / "data", tmp_path / "cache"))
    store = open_store(tmp_path / "store", registry(PLUGINS).record_types())
    store.apply(DAY.id, DISPATCHER, "kernel.import", [Put(DAY), *map(Put, ENGINEERS), *map(Put, ORDERS)], CLOCK)
    return Runtime(store=store, registry=registry, deployer=deployer, clock=lambda: CLOCK)


@pytest.mark.slow
def test_the_ortools_engine_plans_a_day_that_the_validator_accepts(runtime):
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=day.params_for(runtime, ()))

    plan = day.commit(runtime, request, day.compute(runtime, request))
    view = open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, 0), request.params, plan)
    evaluation = view.evaluate(plan.routes)

    assert plan.engine == "engine-ortools@1.0.0" and plan.notes == ()
    assert evaluation.violations == () and evaluation.unassigned == ()
    assert all(route.break_span for route in evaluation.routes.values() if route.visits)
