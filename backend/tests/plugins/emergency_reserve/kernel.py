"""Исполнение базы для плагинов резерва: загрузчик, хранилище, вид и игрушечные старт, переезд, правила, движок."""

import math
import sys
import types
from dataclasses import dataclass
from functools import cache

from planner.kernel.api import StartPoint
from planner.kernel.changes import Actor, Put
from planner.kernel.manifest import Manifest
from planner.kernel.records import Day, Engineer, Order, Point
from planner.kernel.runtime import day, loader
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime, open_view
from planner.kernel.settings import Layer
from planner.kernel.terms import Allowed, DropPrice, RouteWindow
from planner.kernel.vocabulary import Solution, Supports, TravelMatrix

DAY = Day(id="d1", date="2026-10-19")
CLOCK = "2026-10-19T08:00:00+03:00"
DISPATCHER = Actor(kind="session", id="s1")
DEPOT = Point(55.75, 37.60)
SPEED = {"car": 500, "foot": 80}
PER_ROUTE = 3
SOLVING = ("toy-start", "toy-travel", "toy-duration", "toy-rules")


def metres(a, b):
    return round(math.dist((a.lat * 111_000, a.lon * 63_000), (b.lat * 111_000, b.lon * 63_000)))


@dataclass(frozen=True)
class StraightLine:
    speed: int

    def matrix(self, points, view):
        distance = tuple(tuple(metres(a, b) for b in points) for a in points)
        return TravelMatrix(
            time_min=tuple(tuple(math.ceil(v / self.speed) for v in row) for row in distance), distance_m=distance
        )

    def path(self, points, view):
        return None


@dataclass(frozen=True)
class FirstFit:
    """Каждая заявка по рангу к первому по id без учёта регистра маршруту, который её может, с местом и вместимостью."""

    def solve(self, instance, progress, view):
        routes = {spec.id: [] for spec in sorted(instance.routes, key=lambda spec: spec.id.casefold())}
        left = {spec.id: dict(spec.capacity) for spec in instance.routes}
        for order in sorted(instance.orders, key=lambda spec: (spec.rank, spec.id)):
            for route_id, taken in routes.items():
                allowed = order.allowed is None or route_id in order.allowed
                fits = all(left[route_id].get(kind, 0) >= amount for kind, amount in order.demand.items())
                if allowed and fits and len(taken) < PER_ROUTE:
                    taken.append(order.id)
                    left[route_id] = {k: v - order.demand.get(k, 0) for k, v in left[route_id].items()}
                    break
        return Solution(instance_id=instance.id, routes={key: tuple(value) for key, value in routes.items()})


def start_of(engineer, view):
    place = engineer.fields.get("start")
    return StartPoint(Point(place["lat"], place["lon"]) if place else DEPOT)


def rules(view, nodes):
    engineers = [view.get(Engineer, engineer_id) for engineer_id in nodes.start_node]
    for order_id in nodes.order_node:
        skill = view.get(Order, order_id).fields.get("skill")
        if skill:
            yield Allowed(order_id, frozenset(e.id for e in engineers if skill in e.fields.get("skills", ())))


def shifts(view, nodes):
    for engineer_id in nodes.start_node:
        fields = view.get(Engineer, engineer_id).fields
        yield RouteWindow(engineer_id, fields.get("shift_start", 0), fields.get("shift_end", 1440))


def coverage(view, nodes):
    for order_id in nodes.order_node:
        urgent = view.get(Order, order_id).fields.get("priority") == "urgent"
        yield DropPrice(order_id, "emergency" if urgent else "coverage", 1000)


def module(plugin_id, register, **fields):
    plugin = types.ModuleType(f"planner.plugins.{plugin_id.replace('-', '_')}")
    plugin.MANIFEST = Manifest(id=plugin_id, version="1.0.0", contract="1.0", **fields)
    plugin.register = register
    return plugin


TOYS = (
    module("toy-start", lambda api: api.add("start-point", start_of), provides=("start-point",)),
    module(
        "toy-travel",
        lambda api: [api.add("travel-time", StraightLine(speed), key=mode) for mode, speed in SPEED.items()],
        provides=("travel-time:car", "travel-time:foot"),
    ),
    module(
        "toy-duration",
        lambda api: api.add("duration", lambda order, view: order.fields.get("minutes", 60)),
        provides=("duration",),
    ),
    module(
        "toy-rules",
        lambda api: (api.add("constraints", rules), api.add("objective", coverage)),
        uses=("allowed", "drop-price"),
    ),
    module("toy-shift", lambda api: api.add("constraints", shifts), uses=("route-window",)),
    module(
        "toy-engine",
        lambda api: api.add("engine", FirstFit()),
        provides=("engine",),
        requires=("instance", "travel-time"),
        supports=Supports(features=frozenset({"allowed", "capacity", "drop-price", "fixed-price", "initial-solution"})),
    ),
)


def make_runtime(tmp_path, monkeypatch, plugins, engineers, orders, engine="toy-engine"):
    """Runtime с плагинами из пакета, игрушками и движком engine; день, инженеры и заявки уже в хранилище."""
    for plugin in TOYS:
        monkeypatch.setitem(sys.modules, plugin.__name__, plugin)
    settings = {"kernel": {"tiers": ["emergency", "coverage", "engineers"], "time_limit_s": 6, "no_improve_s": 1}}
    deployer = Layer(name="deployer", plugins=(*plugins, *SOLVING, engine), settings=settings)
    registry = cache(lambda chosen: loader.load(chosen, deployer, tmp_path / "data", tmp_path / "cache"))
    store = open_store(tmp_path / "store", registry(deployer.plugins).record_types())
    puts = [Put(DAY), *map(Put, engineers), *map(Put, orders)]
    store.apply(DAY.id, DISPATCHER, "kernel.import", puts, CLOCK)
    return Runtime(store=store, registry=registry, deployer=deployer, clock=lambda: CLOCK)


def params(runtime, settings=None):
    """Параметры варианта со слоем plan с настройками плагинов."""
    return day.params_for(runtime, (Layer(name="plan", settings=settings or {}),))


def compute(runtime, settings=None):
    """Расчёт без записи для варианта с этими настройками."""
    return day.compute(runtime, day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params(runtime, settings)))


def view_of(runtime, settings=None, plan=None):
    """Вид базы в начале дня для варианта с этими настройками."""
    return open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, 0), params(runtime, settings), plan)
