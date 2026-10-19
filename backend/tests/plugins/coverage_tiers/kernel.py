"""Настоящее исполнение базы для плагинов цели: слой деплойера из runtime/deployer.json и игрушечные поставщики."""

import sys
from dataclasses import dataclass
from functools import cache

from planner.kernel.api import StartPoint
from planner.kernel.changes import Actor, Put
from planner.kernel.records import Day, Engineer, Order, Point
from planner.kernel.runtime import day, loader
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime, open_view
from planner.kernel.settings import Layer
from planner.kernel.terms import RouteWindow
from planner.kernel.vocabulary import Solution, Supports

from tests.kernel.runtime.test_end_to_end import TOYS, module

DAY = Day(id="d1", date="2026-10-19")
CLOCK = "2026-10-19T08:00:00+03:00"
DISPATCHER = Actor(kind="session", id="s1")
DEPOT = Point(55.75, 37.60)
READY_AT = 540
METRES_PER_DEGREE_LAT = 111_000
TOY_PROVIDERS = ("toy-start-field", "toy-travel", "toy-duration")
TOY_ENGINE = "toy-spread"
FEATURES = frozenset({
    "order-window",
    "route-window",
    "allowed",
    "drop-price",
    "distance-price",
    "fixed-price",
    "soft-start-upper",
})


def north(metres: float) -> Point:
    """Точка севернее склада на metres."""
    return Point(DEPOT.lat + metres / METRES_PER_DEGREE_LAT, DEPOT.lon)


def order(order_id: str, metres: float, **fields) -> Order:
    """Заявка в metres к северу от склада с полями входных данных."""
    return Order(id=order_id, point=north(metres), fields=fields)


def engineer(engineer_id: str, start_m: float | None = None) -> Engineer:
    """Инженер на машине; start_m задаёт старт севернее склада, иначе старт со склада."""
    fields = {} if start_m is None else {"start": {"lat": north(start_m).lat, "lon": DEPOT.lon}}
    return Engineer(id=engineer_id, name=engineer_id, mode="car", fields=fields)


@dataclass(frozen=True)
class Spread:
    """Игрушечный движок: заявки по кругу между разрешёнными маршрутами."""

    def solve(self, instance, progress, view):
        given = {spec.id: [] for spec in instance.routes}
        for index, spec in enumerate(instance.orders):
            allowed = sorted(given if spec.allowed is None else spec.allowed)
            if allowed:
                given[allowed[index % len(allowed)]].append(spec.id)
        return Solution(instance_id=instance.id, routes={route: tuple(ids) for route, ids in given.items()})


def field_start(engineer, view):
    start = engineer.fields.get("start")
    return StartPoint(Point(start["lat"], start["lon"]) if start else DEPOT, ready_at=READY_AT)


def shift(end):
    """Плагин смены: все маршруты с READY_AT до end."""
    return module(
        f"toy-shift-{end}",
        lambda api: api.add(
            "constraints", lambda view, nodes: [RouteWindow(id, READY_AT, end) for id in nodes.start_node]
        ),
        uses=("route-window",),
    )


OWN_TOYS = (
    module(
        "toy-start-field",
        lambda api: api.add("start-point", field_start),
        provides=("start-point",),
        fields={"engineer": {"start": {"type": "object"}}},
    ),
    module(
        TOY_ENGINE,
        lambda api: api.add("engine", Spread()),
        provides=("engine",),
        requires=("instance", "travel-time"),
        supports=Supports(features=FEATURES),
    ),
)


def make_runtime(tmp_path, monkeypatch, orders, engineers, plugins, extra_toys=()):
    """Runtime со слоем деплойера из runtime/deployer.json (его ярусы) и списком plugins; день уже в хранилище."""
    for plugin in (*TOYS, *OWN_TOYS, *extra_toys):
        monkeypatch.setitem(sys.modules, plugin.__name__, plugin)
    shipped = loader.deployer_layer()
    kernel = {**shipped.settings["kernel"], "time_limit_s": 3, "no_improve_s": 1}
    deployer = Layer(name="deployer", plugins=plugins, settings={**shipped.settings, "kernel": kernel})
    registry = cache(lambda chosen: loader.load(chosen, deployer, tmp_path / "data", tmp_path / "cache"))
    store = open_store(tmp_path / "store", registry(plugins).record_types())
    store.apply(DAY.id, DISPATCHER, "kernel.import", [Put(DAY), *map(Put, engineers), *map(Put, orders)], CLOCK)
    return Runtime(store=store, registry=registry, deployer=deployer, clock=lambda: CLOCK)


def params(runtime, settings=None):
    """Параметры варианта: плагины деплойера и настройки слоя plan."""
    return day.params_for(runtime, (Layer(name="plan", settings=settings or {}),))


def view_of(runtime, settings=None, at_s=0, plan=None):
    """Вид базы в секунду at_s для варианта с этими настройками и планом-основой."""
    return open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, at_s), params(runtime, settings), plan)


def planned(runtime, settings=None):
    """Расчёт через ядро с записью плана и оценка плана валидатором."""
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params(runtime, settings))
    plan = day.commit(runtime, request, day.compute(runtime, request))
    return plan, view_of(runtime, settings, plan=plan).evaluate(plan.routes)
