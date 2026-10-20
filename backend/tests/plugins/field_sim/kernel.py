"""Настоящее исполнение базы для плагинов поля: деплойер из файла, загрузчик, хранилище и игрушки из теста базы."""

import json
import sys
from functools import cache
from pathlib import Path

from planner.kernel.changes import Actor, Put
from planner.kernel.records import Day, Engineer, Order, Plan, Point
from planner.kernel.runtime import day, loader
from planner.kernel.runtime.day import KERNEL_ACTOR
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime, open_view
from planner.kernel.settings import Layer

from tests.kernel.runtime.test_end_to_end import TOYS

DATA = Path(__file__).parents[4] / "data"
CLOCK = "2026-10-19T08:00:00+03:00"
DISPATCHER = Actor(kind="session", id="s1")
DAY = Day(id="d1", date="2026-10-19")
SOLVING = ("toy-start", "toy-travel", "toy-duration", "toy-coverage", "toy-engine")
ORDERS = tuple(Order(id=f"o{index}", point=Point(55.75 + index / 100, 37.60)) for index in range(1, 5))
ENGINEERS = (Engineer(id="e1", name="Иванов", mode="car"), Engineer(id="e2", name="Петров", mode="car"))


def make_runtime(tmp_path, monkeypatch, plugins, engineers=ENGINEERS):
    """Runtime по файлу деплойера со списком plugins; день, инженеры и заявки уже в хранилище."""
    for plugin in TOYS:
        monkeypatch.setitem(sys.modules, plugin.__name__, plugin)
    config = tmp_path / "deployer.json"
    config.write_text(json.dumps({"plugins": list(plugins), "required": [], "settings": {}}), encoding="utf-8")
    deployer = loader.deployer_layer(config)
    registry = cache(lambda chosen: loader.load(chosen, deployer, DATA, tmp_path / "cache"))
    store = open_store(tmp_path / "store", registry(tuple(plugins)).record_types())
    records = [Put(DAY), *map(Put, engineers), *map(Put, ORDERS)]
    store.apply(DAY.id, DISPATCHER, "kernel.import", records, CLOCK)
    return Runtime(store=store, registry=registry, deployer=deployer, clock=lambda: CLOCK)


def params(runtime, settings=None):
    """Параметры варианта: плагины деплойера и настройки слоя plan."""
    return day.params_for(runtime, (Layer(name="plan", settings=settings or {}),))


def selected_plan(runtime, settings=None):
    """План расчёта, записанный и выбранный к исполнению."""
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params(runtime, settings))
    plan = day.commit(runtime, request, day.compute(runtime, request))
    day.select(runtime, DISPATCHER, plan.id)
    return runtime.store.records(DAY.id).get(Plan, plan.id)


def view_at(runtime, plan, at_s):
    """Вид базы в секунду at_s для выбранного плана, как его видят часы дня."""
    return open_view(runtime, KERNEL_ACTOR, day.state_at(runtime, DAY.id, at_s), plan.params, plan)
