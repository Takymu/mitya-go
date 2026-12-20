"""Настоящее исполнение базы для плагинов ограничений: загрузчик, хранилище, вид и игрушечные старт, переезд, длительность, движок."""

import math
import sys
from dataclasses import dataclass
from functools import cache

from planner.kernel.api import StartPoint
from planner.kernel.changes import Actor, Put
from planner.kernel.records import Day, Point
from planner.kernel.runtime import day, loader
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime, open_view
from planner.kernel.settings import Layer
from planner.kernel.vocabulary import FEATURES, Solution, Supports, TravelMatrix
from planner.paths import DATA_DIR

from tests.kernel.runtime.test_end_to_end import module

CLOCK = "2026-10-19T08:00:00+03:00"
DISPATCHER = Actor(kind="session", id="s1")
DAY = Day(id="d1", date="2026-10-19")
DEPOT = Point(55.75, 37.60)
RULES = ("skills-equipment", "time-windows", "lunch-break")
TIERS = ("emergency", "coverage", "engineers", "km")
SPEED_M_PER_MIN = {"car": 500, "foot": 80}


def metres(a, b):
    return round(math.dist((a.lat * 111_000, a.lon * 63_000), (b.lat * 111_000, b.lon * 63_000)))


@dataclass(frozen=True)
class StraightLine:
    speed: int

    def matrix(self, points, view):
        distance = tuple(tuple(metres(a, b) for b in points) for a in points)
        return TravelMatrix(
            time_min=tuple(tuple(math.ceil(value / self.speed) for value in row) for row in distance),
            distance_m=distance,
        )

    def path(self, points, view):
        return None


@dataclass(frozen=True)
class FirstAllowed:
    def solve(self, instance, progress, view):
        routes = {spec.id: [] for spec in instance.routes}
        for order in sorted(instance.orders, key=lambda spec: (spec.window.start if spec.window else 0, spec.id)):
            chosen = next((route for route in routes if order.allowed is None or route in order.allowed), None)
            if chosen is not None:
                routes[chosen].append(order.id)
        return Solution(instance_id=instance.id, routes={route: tuple(ids) for route, ids in routes.items()})


def travel(api):
    for mode, speed in SPEED_M_PER_MIN.items():
        api.add("travel-time", StraightLine(speed), key=mode)


TOYS = (
    module(
        "toy-start",
        lambda api: api.add("start-point", lambda engineer, view: StartPoint(DEPOT)),
        provides=("start-point",),
    ),
    module("toy-travel", travel, provides=tuple(f"travel-time:{mode}" for mode in SPEED_M_PER_MIN)),
    module(
        "toy-duration",
        lambda api: api.add("duration", lambda order, view: order.fields.get("duration_min", 30)),
        provides=("duration",),
    ),
    module(
        "toy-engine",
        lambda api: api.add("engine", FirstAllowed()),
        provides=("engine",),
        supports=Supports(features=FEATURES),
    ),
)


def make_runtime(tmp_path, monkeypatch, engineers, orders, toys=TOYS, engines=(), kernel=None, deployed=None):
    """Runtime с плагинами ограничений и движками engines из пакета и игрушками; день уже в хранилище."""
    for plugin in toys:
        monkeypatch.setitem(sys.modules, plugin.__name__, plugin)
    plugins = (*(plugin.MANIFEST.id for plugin in toys), *engines, *RULES)
    settings = {"kernel": {"tiers": TIERS, **(kernel or {})}, **(deployed or {})}
    deployer = Layer(name="deployer", plugins=plugins, settings=settings)
    registry = cache(lambda chosen: loader.load(chosen, deployer, DATA_DIR, tmp_path / "cache"))
    store = open_store(tmp_path / "store", registry(plugins).record_types())
    store.apply(DAY.id, DISPATCHER, "kernel.import", [Put(DAY), *map(Put, engineers), *map(Put, orders)], CLOCK)
    return Runtime(store=store, registry=registry, deployer=deployer, clock=lambda: CLOCK)


def params(runtime, settings=None):
    """Параметры варианта со всеми плагинами деплойера и настройками слоя plan."""
    return day.params_for(runtime, (Layer(name="plan", settings=settings or {}),))


def view_of(runtime, settings=None, at_s=0, plan=None):
    """Вид базы в секунду at_s."""
    return open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, at_s), params(runtime, settings), plan)


def compute(runtime, settings=None):
    """Расчёт без записи."""
    return day.compute(runtime, day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params(runtime, settings)))
