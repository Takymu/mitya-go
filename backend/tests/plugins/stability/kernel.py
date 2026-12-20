"""Настоящее исполнение базы для плагинов цели: ярусы решения 30 и игрушечные старт, переезд, покрытие, движок."""

import math
import sys
import types
from dataclasses import dataclass
from functools import cache

from planner.kernel.api import StartPoint
from planner.kernel.changes import Actor, Put
from planner.kernel.manifest import Manifest
from planner.kernel.records import Day, Engineer, Event, Order, Point
from planner.kernel.runtime import day, loader
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime, open_view
from planner.kernel.settings import Layer
from planner.kernel.terms import DropPrice
from planner.kernel.vocabulary import Solution, Supports, TravelMatrix

CLOCK = "2026-10-19T08:00:00+03:00"
DISPATCHER = Actor(kind="session", id="s1")
OFFICE = Point(55.70, 37.70, "Офис участка")
DAY = Day(
    id="d1", date="2026-10-19", fields={"office": {"address": OFFICE.address, "lat": OFFICE.lat, "lon": OFFICE.lon}}
)
ENGINEERS = (Engineer(id="e1", name="Иванов", mode="car"), Engineer(id="e2", name="Петров", mode="car"))
KM_EAST = {"o1": 2, "o2": 4, "o3": 30, "o4": 32}
ORDERS = tuple(Order(id=id, point=Point(OFFICE.lat, OFFICE.lon + km / 63)) for id, km in KM_EAST.items())
TIERS = ("emergency", "coverage", "engineers", "km")
REPAIR = 1000
SOLVING = ("toy-start", "toy-travel", "toy-duration", "toy-coverage")
OURS = ("zones", "stability", "load-balance")
FEATURES = frozenset(
    {
        "order-window",
        "route-window",
        "drop-price",
        "pair-price",
        "leg-price",
        "load-spread",
        "zone-return",
        "initial-solution",
    }
)


def metres(a, b):
    """Прямая в метрах по плоской сетке Москвы."""
    return round(math.dist((a.lat * 111_000, a.lon * 63_000), (b.lat * 111_000, b.lon * 63_000)))


@dataclass(frozen=True)
class StraightLine:
    """Переезд по прямой со скоростью 500 м в минуту."""

    def matrix(self, points, view):
        distance = tuple(tuple(metres(a, b) for b in points) for a in points)
        return TravelMatrix(
            time_min=tuple(tuple(math.ceil(m / 500) for m in row) for row in distance), distance_m=distance
        )

    def path(self, points, view):
        return None


@dataclass(frozen=True)
class KeepOrFirst:
    """Движок: стартовое решение как есть, остальные заявки в конец первого маршрута."""

    def solve(self, instance, progress, view):
        routes = {spec.id: list(instance.initial.get(spec.id, ())) for spec in instance.routes}
        placed = {order_id for ids in routes.values() for order_id in ids}
        routes[instance.routes[0].id] += [spec.id for spec in instance.orders if spec.id not in placed]
        return Solution(instance_id=instance.id, routes={id: tuple(ids) for id, ids in routes.items()})


def module(plugin_id, register, **fields):
    """Модуль игрушечного плагина под именем пакета плагинов."""
    plugin = types.ModuleType(f"planner.plugins.{plugin_id.replace('-', '_')}")
    plugin.MANIFEST = Manifest(id=plugin_id, version="1.0.0", contract="1.0", **fields)
    plugin.register = register
    return plugin


TOYS = (
    module(
        "toy-start", lambda api: api.add("start-point", lambda e, view: StartPoint(OFFICE)), provides=("start-point",)
    ),
    module("toy-travel", lambda api: api.add("travel-time", StraightLine(), key="car"), provides=("travel-time:car",)),
    module("toy-duration", lambda api: api.add("duration", lambda order, view: 30), provides=("duration",)),
    module(
        "toy-coverage",
        lambda api: api.add(
            "objective", lambda view, nodes: [DropPrice(id, "coverage", REPAIR) for id in nodes.order_node]
        ),
        uses=("drop-price",),
    ),
    module(
        "toy-engine",
        lambda api: api.add("engine", KeepOrFirst()),
        provides=("engine",),
        requires=("instance",),
        supports=Supports(features=FEATURES),
    ),
)


def make_runtime(tmp_path, monkeypatch, plugins, engine="toy-engine"):
    """Runtime со слоем деплойера из runtime/deployer.json, где включены plugins; день и заявки уже в хранилище."""
    for toy in TOYS:
        monkeypatch.setitem(sys.modules, toy.__name__, toy)
    deployer = loader.deployer_layer().model_copy(update={"plugins": (*SOLVING, *plugins, engine)})
    registry = cache(lambda chosen: loader.load(chosen, deployer, tmp_path / "data", tmp_path / "cache"))
    store = open_store(tmp_path / "store", registry(deployer.plugins).record_types())
    store.apply(DAY.id, DISPATCHER, "kernel.import", [Put(DAY), *map(Put, ENGINEERS), *map(Put, ORDERS)], CLOCK)
    return Runtime(store=store, registry=registry, deployer=deployer, clock=lambda: CLOCK)


def params(runtime, settings=None):
    """Параметры варианта со слоем plan: настройки плагинов поверх деплойера."""
    return day.params_for(runtime, (Layer(name="plan", settings=settings or {}),))


def view_of(runtime, settings=None, plan=None):
    """Вид базы в начале дня для варианта с этими настройками и планом."""
    return open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, 0), params(runtime, settings), plan)


def planned(runtime, settings=None, events=(), base=None):
    """Расчёт и запись плана игрушечным движком; base это план-основа."""
    request = day.PlanRequest(
        day_id=DAY.id,
        actor=DISPATCHER,
        params=params(runtime, settings),
        events=tuple(events),
        base_id=base.id if base else None,
    )
    outcome = day.compute(runtime, request)
    return outcome, day.commit(runtime, request, outcome)


def unavailable(engineer_id):
    """Событие: инженер выбыл до начала дня."""
    return Event(id=f"gone-{engineer_id}", at=0, kind="engineer-unavailable", data={"engineer_id": engineer_id})


def ranked(evaluation):
    """Цена по ярусам в порядке решения 30: меньший кортеж это лучший план."""
    return tuple(evaluation.cost[tier] for tier in TIERS)
