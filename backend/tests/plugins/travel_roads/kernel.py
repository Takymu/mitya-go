"""Настоящее исполнение базы для плагинов переезда, точки демо-сценария и поддельный сервер OSRM."""

import itertools
import sys
from dataclasses import replace
from functools import cache

import httpx
from planner.core.validate import Geo
from planner.ingest.store import load
from planner.kernel.changes import Actor, Put
from planner.kernel.records import Day, Engineer, Order, Point
from planner.kernel.runtime import day, loader
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime, open_view
from planner.kernel.settings import Layer

from tests.kernel.runtime.test_end_to_end import TOYS

CLOCK = "2026-10-19T08:00:00+03:00"
DISPATCHER = Actor(kind="session", id="s1")
DAY = Day(id="d1", date="2026-10-19")
ENGINEERS = (
    Engineer(id="e1", name="Иванов", mode="car"),
    Engineer(id="e2", name="Петров", mode="foot"),
    Engineer(id="e3", name="Сидоров", mode="bike"),
)
ORDERS = tuple(Order(id=f"o{index}", point=Point(55.75 + index / 100, 37.60)) for index in range(1, 7))
TRAVEL = ("travel-roads", "travel-basic")
SOLVING = ("toy-start", "toy-duration", "toy-coverage", "toy-engine")
OSRM = "http://osrm.test"


def make_runtime(tmp_path, monkeypatch, settings=None, extra=(), cache_dir=None):
    """Runtime с плагинами переезда, игрушками базы и extra; слой деплойера с settings, день с инженерами и заявками."""
    for plugin in (*TOYS, *extra):
        monkeypatch.setitem(sys.modules, plugin.__name__, plugin)
    plugins = (*TRAVEL, *SOLVING, *(plugin.MANIFEST.id for plugin in extra))
    deployer = Layer(name="deployer", plugins=plugins, settings=settings or {})
    caches = cache_dir or tmp_path / "cache"
    registry = cache(lambda chosen: loader.load(chosen, deployer, tmp_path / "data", caches))
    store = open_store(tmp_path / "store", registry(plugins).record_types())
    store.apply(DAY.id, DISPATCHER, "kernel.import", [Put(DAY), *map(Put, ENGINEERS), *map(Put, ORDERS)], CLOCK)
    return Runtime(store=store, registry=registry, deployer=deployer, clock=lambda: CLOCK)


def view_of(runtime, on_note=None):
    """Вид базы в начале дня для набора плагинов деплойера; заметки поставщиков идут в on_note."""
    view = open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, 0), day.params_for(runtime, ()))
    return replace(view, on_note=on_note)


def compute(runtime):
    """Расчёт без записи для набора плагинов деплойера."""
    return day.compute(runtime, day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=day.params_for(runtime, ())))


def demo_points():
    """Точки демо-сценария в порядке, в котором их собирает первый этап: заявки, офис, старты."""
    return Geo(load("demo")).travel.points


class FakeOsrm:
    """Сервер OSRM для httpx.get: таблица по сетке, линия с серединой каждого отрезка; refusals: служба -> (HTTP, код)."""

    def __init__(self, up=True, refusals=None):
        self.up = up
        self.refusals = refusals or {}
        self.urls = []

    def __call__(self, url, params=None, timeout=None):
        self.urls.append(url)
        if not self.up:
            raise httpx.ConnectError("connection refused")
        request = httpx.Request("GET", url)
        service = service_of(url)
        if service in self.refusals:
            status, code = self.refusals[service]
            return httpx.Response(status, json={"code": code, "message": "refused"}, request=request)
        places = [tuple(map(float, pair.split(","))) for pair in url.rsplit("/", 1)[1].split(";")]
        payload = {"code": "Ok", **(self.table(places) if service == "table" else self.route(places))}
        return httpx.Response(200, json=payload, request=request)

    @staticmethod
    def table(places):
        return {"distances": [[grid_m(a, b) for b in places] for a in places]}

    @staticmethod
    def route(places):
        middles = [((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a, b in itertools.pairwise(places)]
        line = [place for pair in zip(places, middles) for place in pair] + [places[-1]]
        return {"routes": [{"geometry": {"coordinates": [list(place) for place in line]}}]}


def grid_m(a, b):
    """Метры по сетке между точками (долгота, широта)."""
    return abs(a[0] - b[0]) * 63_000 + abs(a[1] - b[1]) * 111_000


def service_of(url):
    """Служба OSRM из адреса запроса: table или route."""
    return url.rsplit("/", 4)[1]
