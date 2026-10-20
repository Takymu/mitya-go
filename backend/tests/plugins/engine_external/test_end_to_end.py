import math
import sys
import types
from dataclasses import dataclass
from functools import cache

import pytest

from planner.kernel import KERNEL
from planner.kernel.api import StartPoint
from planner.kernel.changes import Actor, Put
from planner.kernel.manifest import Manifest
from planner.kernel.messages import message
from planner.kernel.records import Day, Engineer, Order, Point
from planner.kernel.runtime import day, loader
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime, open_view
from planner.kernel.settings import Layer
from planner.kernel.terms import DistancePrice, DropPrice, OrderWindow
from planner.kernel.vocabulary import FEATURES, Solution, Supports, TravelMatrix
from tests.plugins.engine_external.test_engine import fake

DAY = Day(id="d1", date="2026-10-19")
CLOCK = "2026-10-19T08:00:00+03:00"
DISPATCHER = Actor(kind="session", id="s1")
DEPOT = Point(55.75, 37.60)
TOYS = ("toy-start", "toy-travel", "toy-duration", "toy-rules")
ORDERS = tuple(Order(id=f"o{index:02}", point=Point(55.75 + index / 100, 37.60)) for index in range(1, 9))
ENGINEERS = (Engineer(id="e1", name="Иванов", mode="car"), Engineer(id="e2", name="Петров", mode="car"))


def metres(a, b):
    return round(math.dist((a.lat * 111_000, a.lon * 63_000), (b.lat * 111_000, b.lon * 63_000)))


@dataclass(frozen=True)
class StraightLine:
    def matrix(self, points, view):
        distance = tuple(tuple(metres(a, b) for b in points) for a in points)
        minutes = tuple(tuple(math.ceil(value / 500) for value in row) for row in distance)
        return TravelMatrix(time_min=minutes, distance_m=distance)

    def path(self, points, view):
        return None


@dataclass(frozen=True)
class AllOnFirst:
    def solve(self, instance, progress, view):
        return Solution(instance_id=instance.id, routes={instance.routes[0].id: tuple(o.id for o in instance.orders)})


def constraints(view, nodes):
    yield OrderWindow("o01", 540, 660)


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


MODULES = (
    module(
        "toy-start",
        lambda api: api.add("start-point", lambda engineer, view: StartPoint(DEPOT, 540)),
        provides=("start-point",),
    ),
    module("toy-travel", lambda api: api.add("travel-time", StraightLine(), key="car"), provides=("travel-time:car",)),
    module("toy-duration", lambda api: api.add("duration", lambda order, view: 30), provides=("duration",)),
    module("toy-rules", rules, uses=("order-window", "drop-price", "distance-price")),
    module("toy-minutes", lambda api: None, uses=("minute-price",)),
    module(
        "toy-engine",
        lambda api: api.add("engine", AllOnFirst()),
        provides=("engine",),
        supports=Supports(features=FEATURES),
    ),
)


@pytest.fixture
def plan_day(tmp_path, monkeypatch):
    for plugin in MODULES:
        monkeypatch.setitem(sys.modules, plugin.__name__, plugin)

    def plan(plugins, mode, engine=None):
        kernel = {"time_limit_s": 3, "no_improve_s": 1, "engine": engine}
        settings = {"kernel": kernel, "engine-external": {"command": fake(mode)}}
        deployer = Layer(name="deployer", plugins=plugins, settings=settings)
        registry = cache(lambda ids: loader.load(ids, deployer, tmp_path / "data", tmp_path / "cache"))
        store = open_store(tmp_path / plugins[-1] / mode, registry(plugins).record_types())
        store.apply(DAY.id, DISPATCHER, "kernel.import", [Put(DAY), *map(Put, ENGINEERS), *map(Put, ORDERS)], CLOCK)
        runtime = Runtime(store=store, registry=registry, deployer=deployer, clock=lambda: CLOCK)
        request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=day.params_for(runtime, ()))
        found = day.commit(runtime, request, day.compute(runtime, request))
        view = open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, 0), request.params, found)
        return found, view.evaluate(found.routes)

    return plan


def test_the_kernel_plans_a_day_with_the_external_solver_and_the_validator_accepts_it(plan_day):
    plan, evaluation = plan_day((*TOYS, "engine-external"), "greedy")

    assert plan.engine == "engine-external@1.0.0" and plan.notes == ()
    assert evaluation.violations == () and evaluation.unassigned == ()


def test_a_wrong_answer_moves_the_day_to_the_next_engine(plan_day):
    plan, _ = plan_day((*TOYS, "engine-external", "toy-engine"), "stranger")

    assert plan.engine == "toy-engine@1.0.0"
    assert [note.key for note in plan.notes] == ["kernel.solution.order", "kernel.engine.fallback"]


def test_a_rule_the_external_solver_lacks_keeps_it_out_of_the_run(plan_day):
    plan, _ = plan_day((*TOYS, "toy-minutes", "engine-external", "toy-engine"), "greedy")

    assert plan.engine == "toy-engine@1.0.0"


def test_a_chosen_engine_that_lacks_a_rule_is_noted_as_unavailable(plan_day):
    plan, _ = plan_day((*TOYS, "toy-minutes", "engine-external", "toy-engine"), "greedy", "engine-external")

    assert plan.engine == "toy-engine@1.0.0"
    assert message(KERNEL, "engine.unavailable", engine="engine-external", next="toy-engine") in plan.notes
