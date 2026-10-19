"""Настоящее исполнение базы для плагинов старта: загрузчик, хранилище, вид и игрушечные переезд, длительность и движок."""

import sys
import time
from functools import cache

from planner.kernel.changes import Actor, Put
from planner.kernel.records import Day, Engineer, Order, Point
from planner.kernel.runtime import commands, day, loader
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime, open_view
from planner.kernel.settings import Layer

from tests.kernel.runtime.test_end_to_end import TOYS, module

CLOCK = "2026-10-19T08:00:00+03:00"
DISPATCHER = Actor(kind="session", id="s1")
OFFICE = {"address": "Офис участка", "lat": 55.70, "lon": 37.70}
BASE = {"address": "База Кашира", "lat": 54.83, "lon": 38.15}
HOME = {"address": "Дом Иванова", "lat": 55.80, "lon": 37.50}
DAY = Day(id="d1", date="2026-10-19", fields={"office": OFFICE})
ENGINEERS = (
    Engineer(id="e1", name="Иванов", mode="car", fields={"start": OFFICE, "home": HOME}),
    Engineer(id="e2", name="Петров", mode="car", fields={"start": BASE, "workforce_id": "w2"}),
)
ORDERS = tuple(Order(id=f"o{index}", point=Point(55.70 + index / 50, 37.70)) for index in range(1, 5))
SOLVING = ("toy-travel", "toy-duration", "toy-coverage", "toy-engine")
ALL = ("start-home", "start-office", *SOLVING)
IMPORTER = module("toy-import", lambda api: api.add("importers", lambda files, view: list(map(Put, ORDERS)), key="orders"))


def make_runtime(tmp_path, monkeypatch, engineers=ENGINEERS, the_day=DAY):
    """Runtime с плагинами старта из пакета и игрушками из теста базы; день, инженеры и заявки уже в хранилище."""
    for plugin in (*TOYS, IMPORTER):
        monkeypatch.setitem(sys.modules, plugin.__name__, plugin)
    deployer = Layer(name="deployer", plugins=(*ALL, "toy-import"))
    registry = cache(lambda plugins: loader.load(plugins, deployer, tmp_path / "data", tmp_path / "cache"))
    store = open_store(tmp_path / "store", registry(ALL).record_types())
    records = [Put(the_day), *map(Put, engineers), *map(Put, ORDERS)]
    store.apply(the_day.id, DISPATCHER, "kernel.import", records, CLOCK)
    return Runtime(store=store, registry=registry, deployer=deployer, clock=lambda: CLOCK)


def params(runtime, plugins, settings=None):
    """Параметры варианта со слоем plan: порядок плагинов и их настройки."""
    return day.params_for(runtime, (Layer(name="plan", plugins=plugins, settings=settings or {}),))


def view_of(runtime, plugins, settings=None, at_s=0):
    """Вид базы в секунду at_s для варианта с этими плагинами и настройками."""
    chosen = params(runtime, plugins, settings)
    return open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, at_s), chosen)


def compute(runtime, plugins, settings=None):
    """Расчёт без записи для варианта с этими плагинами и настройками."""
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params(runtime, plugins, settings))
    return day.compute(runtime, request)


def imported(runtime):
    """Импорт заявок дня через точку importers с хуками after:import; ждёт конца операции."""
    runner = commands.operations(runtime)
    started = runner.start_import("toy-import.orders", {}, DISPATCHER, DAY.id)
    deadline = time.monotonic() + 2
    while runner.get(started.id).state == "running" and time.monotonic() < deadline:
        time.sleep(0.005)
    return runner.get(started.id)
