"""Настоящее исполнение базы для плагинов после расчёта: загрузчик с деплойером, хранилище и игрушки из теста базы."""

import sys
from functools import cache

from planner.kernel.changes import Actor, Put
from planner.kernel.records import Day, Engineer, Order, Point
from planner.kernel.runtime import day, loader
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime, open_view
from planner.kernel.settings import Layer

from tests.kernel.runtime.test_end_to_end import TOYS

CLOCK = "2026-10-19T08:00:00+03:00"
DISPATCHER = Actor(kind="session", id="s1")
DAY = Day(id="d1", date="2026-10-19", title="Юго-Восток")
SHIFT = {"shift_start": 480, "shift_end": 1080}
WINDOW = {"window_start": 540, "window_end": 1080}
ENGINEERS = (Engineer("e1", "Иванов", "car", fields=SHIFT), Engineer("e2", "Петров", "car", fields=SHIFT))
NORMAL = {"priority": "normal"}
REPORTED = {"priority": "urgent", "reported_at": 540}
ORDERS = tuple(
    Order(f"o{index}", Point(55.75 + index / 100, 37.60, f"ул. Мира, {index}"), {**fields, **WINDOW})
    for index, fields in enumerate((REPORTED, NORMAL, NORMAL, NORMAL), 1)
)
SOLVING = ("toy-start", "toy-travel", "toy-duration", "toy-coverage", "toy-engine")


def make_runtime(tmp_path, monkeypatch, plugins):
    """Runtime, где деплойер включает игрушки расчёта и plugins; день, инженеры и заявки уже в хранилище."""
    for plugin in TOYS:
        monkeypatch.setitem(sys.modules, plugin.__name__, plugin)
    deployer = Layer(name="deployer", plugins=(*SOLVING, *plugins))
    registry = cache(lambda ids: loader.load(ids, deployer, tmp_path / "data", tmp_path / "cache"))
    store = open_store(tmp_path / "store", registry(deployer.plugins).record_types())
    store.apply(DAY.id, DISPATCHER, "kernel.import", [Put(DAY), *map(Put, ENGINEERS), *map(Put, ORDERS)], CLOCK)
    return Runtime(store=store, registry=registry, deployer=deployer, clock=lambda: CLOCK)


def request(runtime, base_id=None):
    """Запрос расчёта дня с параметрами деплойера."""
    return day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=day.params_for(runtime, ()), base_id=base_id)


def committed(runtime, base_id=None):
    """Расчёт и запись плана; base_id даёт план-основу, он станет родителем."""
    asked = request(runtime, base_id)
    return day.commit(runtime, asked, day.compute(runtime, asked))


def plan_view(runtime, plan):
    """Вид базы с этим планом в начале дня, как у выгрузки."""
    return open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, 0), plan.params, plan)
