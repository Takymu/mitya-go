"""Настоящее исполнение базы для плагинов длительности: загрузчик с конфигом деплойера, хранилище, вид и расчёт."""

import sys
from functools import cache
from pathlib import Path

from planner.kernel.changes import Actor, Put
from planner.kernel.records import Day, Engineer, Order, Point
from planner.kernel.runtime import day, loader
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime, open_view
from planner.kernel.settings import Layer

from tests.kernel.runtime.test_end_to_end import TOYS

DATA = Path(__file__).parents[4] / "data"
CLOCK = "2026-10-19T08:00:00+03:00"
DISPATCHER = Actor(kind="session", id="s1")
DAY = Day(id="d1", date="2026-10-19")
ENGINEERS = (Engineer(id="e1", name="Иванов", mode="car"), Engineer(id="e2", name="Петров", mode="car"))
NORMATIVE = ("duration-normative",)
VARIABLE = ("duration-variable", "duration-normative")
SOLVING = ("toy-start", "toy-travel", "toy-coverage", "toy-engine")


def make_runtime(tmp_path, monkeypatch, orders):
    """Runtime с плагинами длительности из пакета, игрушками базы и справочниками data/; заявки уже в хранилище."""
    for plugin in TOYS:
        monkeypatch.setitem(sys.modules, plugin.__name__, plugin)
    deployer = Layer(name="deployer", plugins=(*VARIABLE, *SOLVING))
    registry = cache(lambda plugins: loader.load(plugins, deployer, DATA, tmp_path / "cache"))
    store = open_store(tmp_path / "store", registry(deployer.plugins).record_types())
    records = [Put(DAY), *map(Put, ENGINEERS), *map(Put, orders)]
    store.apply(DAY.id, DISPATCHER, "kernel.import", records, CLOCK)
    return Runtime(store=store, registry=registry, deployer=deployer, clock=lambda: CLOCK)


def params(runtime, plugins, settings=None):
    """Параметры варианта со слоем plan: порядок плагинов и их настройки."""
    return day.params_for(runtime, (Layer(name="plan", plugins=plugins, settings=settings or {}),))


def view_of(runtime, plugins, settings=None):
    """Вид базы в начале дня для варианта с этими плагинами."""
    return open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, 0), params(runtime, plugins, settings))


def compute(runtime, plugins, settings=None):
    """Расчёт без записи для варианта с этими плагинами."""
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params(runtime, plugins, settings))
    return day.compute(runtime, request)


def order(order_id, **fields):
    """Заявка у Таганки с полями входных данных."""
    return Order(id=order_id, point=Point(55.74, 37.65, "Москва, Таганская улица, 1"), fields=fields)


def from_scenario(old):
    """Заявка базы из заявки старого сценария с именами полей, которые пишет импорт."""
    fields = {
        "work_type": old.work_type,
        "hd_type": old.description,
        "skill": old.skill.value,
        "duration_min": old.duration_min,
        "gigabit": old.attributes.get("gigabit"),
        "address": old.address,
        "address_normalized": old.address_normalized,
    }
    kept = {name: value for name, value in fields.items() if value not in (None, "")}
    return Order(id=old.id, point=Point(old.lat, old.lon, old.address), fields=kept)
