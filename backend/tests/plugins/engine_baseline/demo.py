"""Демо-сценарий этапа 1 в базе: игрушечные плагины старта, переезда, длительности и правил из данных core."""

import sys
import time
import types
from functools import cache

from planner.core import baseline, equipment
from planner.core.models import Transport
from planner.core.travel import TravelModel
from planner.core.validate import check_static
from planner.ingest import store as scenarios
from planner.kernel.api import StartPoint
from planner.kernel.changes import Actor, Put
from planner.kernel.evaluation import Violation
from planner.kernel.manifest import Manifest
from planner.kernel.messages import message
from planner.kernel.records import Day, Engineer, Order, Point
from planner.kernel.runtime import day, loader
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime
from planner.kernel.settings import Layer
from planner.kernel.terms import Allowed, Capacity, Demand, DropPrice, OrderWindow, RouteWindow
from planner.kernel.vocabulary import TravelMatrix

SCENARIO = scenarios.load("demo")
DAY = Day(id="demo", date="2026-10-19")
CLOCK = "2026-10-19T08:00:00+03:00"
DISPATCHER = Actor(kind="session", id="s1")
RULES = ("demo-start", "demo-travel", "demo-duration", "demo-rules")
EQUIPMENT = equipment.load()
SLOW_S = 0.1


@cache
def travel_model(points):
    """Модель переезда core на точках сборки."""
    return TravelModel([(point.lat, point.lon) for point in points])


def mode_travel(mode):
    """Поставщик travel-time:<mode> с временами и расстояниями core."""

    def matrix(points, view):
        model = travel_model(tuple(points))
        times = model.time_min(Transport(mode)).tolist()
        return TravelMatrix(time_min=times, distance_m=model.distance_m().tolist())

    return types.SimpleNamespace(matrix=matrix, path=lambda points, view: None)


def constraints(view, nodes):
    """Окна заявок и смен, навык и транспорт, оборудование: те же правила, что проверяет core."""
    for order_id in nodes.order_node:
        order = SCENARIO.orders_by_id[order_id]
        fit = frozenset(engineer.id for engineer in SCENARIO.engineers if check_static(engineer, order) is None)
        yield OrderWindow(order_id, order.window_start_min, order.window_end_min)
        yield Allowed(order_id, fit)
        yield from (Demand(order_id, kind, amount) for kind, amount in equipment.order_needs(order, EQUIPMENT).items())
    for engineer_id in nodes.start_node:
        engineer = SCENARIO.engineers_by_id[engineer_id]
        yield RouteWindow(engineer_id, engineer.shift_start_min, engineer.shift_end_min)
        yield from (Capacity(engineer_id, kind, amount) for kind, amount in EQUIPMENT.stock.items())


def coverage(view, nodes):
    """Необязательная цена непостановки: OR-Tools без неё считает все заявки обязательными, базовый её отбрасывает."""
    return (DropPrice(order_id, "main", 1_000_000) for order_id in nodes.order_node)


def slow(evaluation, view):
    """Проверка без нарушений, на которую каждая оценка маршрутов тратит SLOW_S."""
    time.sleep(SLOW_S)
    return ()


def refuse_first(evaluation, view):
    """Проверка, которая отвергает заявку V-001 в любом маршруте нарушением без инженера."""
    routed = any(visit.order_id == "V-001" for route in evaluation.routes.values() for visit in route.visits)
    return (Violation(message("demo-check", "first"), order_id="V-001"),) if routed else ()


def module(plugin_id, register, **fields):
    """Модуль плагина в памяти по контракту 1.1."""
    plugin = types.ModuleType(f"planner.plugins.{plugin_id.replace('-', '_')}")
    plugin.MANIFEST = Manifest(id=plugin_id, version="1.0.0", contract="1.1", **fields)
    plugin.register = register
    return plugin


def start(engineer, view):
    """Старт инженера из сценария."""
    point = SCENARIO.engineers_by_id[engineer.id].start
    return StartPoint(Point(point.lat, point.lon))


def register_travel(api):
    """Поставщики переезда для всех видов транспорта."""
    for transport in Transport:
        api.add("travel-time", mode_travel(transport.value), key=transport.value)


MODULES = (
    module("demo-start", lambda api: api.add("start-point", start), provides=("start-point",)),
    module("demo-travel", register_travel, provides=tuple(f"travel-time:{mode.value}" for mode in Transport)),
    module(
        "demo-duration",
        lambda api: api.add("duration", lambda order, view: SCENARIO.orders_by_id[order.id].duration_min),
        provides=("duration",),
    ),
    module("demo-rules", lambda api: api.add("constraints", constraints)),
    module("demo-coverage", lambda api: api.add("objective", coverage)),
    module("demo-tiers", lambda api: api.add("objective", coverage), uses=("drop-price",)),
    module("demo-slow", lambda api: api.add("checks", slow)),
    module("demo-check", lambda api: api.add("checks", refuse_first)),
)


def records(scenario=SCENARIO):
    """День, инженеры и заявки сценария записями базы в порядке файла сценария."""
    engineers = (Engineer(id=item.id, name=item.name, mode=item.transport.value) for item in scenario.engineers)
    orders = (Order(id=item.id, point=Point(item.lat, item.lon, item.address)) for item in scenario.orders)
    return (DAY, *engineers, *orders)


def make_runtime(tmp_path, monkeypatch, deployed, scenario=SCENARIO):
    """Runtime с плагинами деплойера deployed и днём демо-сценария, записи которого пришли в порядке scenario."""
    for plugin in MODULES:
        monkeypatch.setitem(sys.modules, plugin.__name__, plugin)
    deployer = Layer(name="deployer", plugins=deployed, settings={"kernel": {"time_limit_s": 3, "no_improve_s": 1}})
    registry = cache(lambda plugins: loader.load(plugins, deployer, tmp_path / "data", tmp_path / "cache"))
    kept = open_store(tmp_path / "store", registry(deployed).record_types())
    kept.apply(DAY.id, DISPATCHER, "kernel.import", [Put(record) for record in records(scenario)], CLOCK)
    return Runtime(store=kept, registry=registry, deployer=deployer, clock=lambda: CLOCK)


def request(runtime, plugins, events=(), base_id=None, settings=None):
    """Запрос расчёта со слоем плана: набор плагинов варианта, его настройки, события и план-основа."""
    params = day.params_for(runtime, (Layer(name="plan", plugins=plugins, settings=settings or {}),))
    return day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params, events=tuple(events), base_id=base_id)


def compute(runtime, plugins, events=(), base_id=None, settings=None):
    """Расчёт без записи."""
    return day.compute(runtime, request(runtime, plugins, events, base_id, settings))


def selected(runtime, plugins):
    """Расчёт, записанный и выбранный планом дня."""
    asked = request(runtime, plugins)
    plan = day.commit(runtime, asked, day.compute(runtime, asked))
    day.select(runtime, DISPATCHER, plan.id)
    return plan


def stage_one(scenario=SCENARIO):
    """Маршруты базового варианта этапа 1 из core/baseline.py, только непустые."""
    return {route.engineer_id: tuple(route.order_ids) for route in baseline.plan(scenario).routes if route.order_ids}
