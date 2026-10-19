import sys
import types
from dataclasses import dataclass
from functools import cache

import numpy as np
import pytest
from planner.core import travel
from planner.core.models import Transport
from planner.kernel.api import StartPoint
from planner.kernel.changes import Actor, Put
from planner.kernel.manifest import Manifest
from planner.kernel.messages import Message, message
from planner.kernel.records import Day, Engineer, Order, Point
from planner.kernel.runtime import day, loader
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime, open_view
from planner.kernel.settings import Layer
from planner.kernel.terms import DropPrice
from planner.kernel.vocabulary import Solution, Supports, TravelMatrix
from planner.plugins.travel_transit import MANIFEST

from tests.plugins.travel_transit.world import METRO, POINTS, A, B, C, D, FAR, M, at, write

DAY = Day(id="d1", date="2026-10-19")
CLOCK = "2026-10-19T08:00:00+03:00"
DISPATCHER = Actor(kind="session", id="s1")
ORDERS = tuple(Order(id=f"o{index}", point=Point(*place)) for index, place in enumerate((B, C, D, FAR), 1))
ENGINEERS = (Engineer(id="e1", name="Иванов", mode="public"),)
TOYS_ONLY = ("toy-start", "toy-duration", "toy-coverage", "toy-engine")
PLUGINS = ("travel-transit", *TOYS_ONLY)


@dataclass(frozen=True)
class OneRoute:
    def solve(self, instance, progress, view):
        return Solution(instance_id=instance.id, routes={"e1": tuple(order.id for order in instance.orders)})


@dataclass(frozen=True)
class SpeedProfile:
    def matrix(self, points, view):
        minutes, metres = first_stage([(point.lat, point.lon) for point in points])
        return TravelMatrix(time_min=minutes.tolist(), distance_m=metres.tolist())

    def path(self, points, view):
        return None


def module(plugin_id, register, **fields):
    plugin = types.ModuleType(f"planner.plugins.{plugin_id.replace('-', '_')}")
    plugin.MANIFEST = Manifest(id=plugin_id, version="1.0.0", contract="1.0", **fields)
    plugin.register = register
    return plugin


TOYS = (
    module(
        "toy-start", lambda api: api.add("start-point", lambda e, view: StartPoint(Point(*A))), provides=("start-point",)
    ),
    module(
        "toy-public", lambda api: api.add("travel-time", SpeedProfile(), key="public"), provides=("travel-time:public",)
    ),
    module("toy-duration", lambda api: api.add("duration", lambda order, view: 30), provides=("duration",)),
    module(
        "toy-coverage",
        lambda api: api.add("objective", lambda view, nodes: [DropPrice(o, "main", 1000) for o in nodes.order_node]),
        uses=("drop-price",),
    ),
    module(
        "toy-engine",
        lambda api: api.add("engine", OneRoute()),
        provides=("engine",),
        requires=("instance", "travel-time"),
        supports=Supports(features=frozenset({"order-window", "route-window", "drop-price"})),
    ),
)


def make_runtime(tmp_path, monkeypatch, settings=None, metro=METRO):
    for plugin in TOYS:
        monkeypatch.setitem(sys.modules, plugin.__name__, plugin)
    write(tmp_path / "data" / "transit" / "moscow", metro)
    deployer = Layer(name="deployer", plugins=PLUGINS, settings={"travel-transit": settings or {}})
    registry = cache(lambda plugins: loader.load(plugins, deployer, tmp_path / "data", tmp_path / "cache"))
    store = open_store(tmp_path / "store", registry(PLUGINS).record_types())
    store.apply(DAY.id, DISPATCHER, "kernel.import", [Put(DAY), *map(Put, ENGINEERS), *map(Put, ORDERS)], CLOCK)
    return Runtime(store=store, registry=registry, deployer=deployer, clock=lambda: CLOCK)


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    return make_runtime(tmp_path, monkeypatch)


def view_of(runtime, plugins=PLUGINS):
    params = day.params_for(runtime, (Layer(name="plan", plugins=plugins),))
    return open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, 0), params)


def computed(runtime, plugins=PLUGINS):
    params = day.params_for(runtime, (Layer(name="plan", plugins=plugins),))
    return day.compute(runtime, day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params))


def first_stage(points):
    """Минуты профиля скорости общественного транспорта и метры первого этапа без графа."""
    model = travel.TravelModel(points)
    profile = travel.PROFILES[Transport.PUBLIC]
    size = len(points)
    minutes = np.rint([[profile.minutes(model.distance_km(i, j)) for j in range(size)] for i in range(size)])
    np.fill_diagonal(minutes, 0)
    return minutes.astype(np.int64), model.distance_m()


def test_a_small_day_rides_the_network_and_keeps_the_speed_profile_off_it(runtime):
    outcome = computed(runtime)

    visits = outcome.evaluation.routes["e1"].visits
    assert outcome.evaluation.unassigned == ()
    assert [visit.order_id for visit in visits] == ["o1", "o2", "o3", "o4"]
    assert [visit.travel_min for visit in visits[:3]] == [14, 14, 30]
    assert visits[3].travel_min == first_stage([D, FAR])[0][0, 1]


def test_the_plan_notes_how_many_points_are_off_the_network(runtime):
    outcome = computed(runtime)

    texts = {view_of(runtime).text(note) for note in outcome.plan.notes}
    assert texts == {"Точек вне сети транспорта: 1, время в пути до них оценено по средней скорости"}


def test_public_minutes_come_from_the_graph_inside_coverage_and_from_the_old_profile_outside(runtime):
    matrix = view_of(runtime).travel("public", [Point(*place) for place in POINTS])

    public = np.array(matrix.time_min)
    old, metres = first_stage(POINTS)
    assert public[0, 1] == 14 and public[0, 3] == 30
    assert public[0, 1] != old[0, 1]
    assert (public[:, 5] == old[:, 5]).all() and (public[5] == old[5]).all()
    assert np.array_equal(np.array(matrix.distance_m), metres)


@pytest.mark.parametrize(("places", "expected"), [((), ()), ((A,), ((0,),)), ((A, A), ((0, 0), (0, 0)))])
def test_no_point_one_point_and_one_address_twice_need_no_travel(runtime, places, expected):
    matrix = view_of(runtime).travel("public", [Point(*place) for place in places])

    assert matrix.time_min == expected and matrix.distance_m == expected


def test_each_leg_is_drawn_along_the_network_and_a_leg_off_it_is_straight(runtime):
    through, off = view_of(runtime).path("public", [Point(*A), Point(*D), Point(*FAR)])

    assert through[0] == pytest.approx(A) and through[-1] == pytest.approx(D)
    assert any(point == pytest.approx(at(2)) for point in through)
    assert any(point == pytest.approx(M) for point in through)
    assert off == (D, FAR)


def test_the_trip_names_lines_stops_and_waits_in_the_dispatcher_language(runtime):
    view = view_of(runtime)

    answer = view.query("travel-time", "trip", {"points": [A, D, FAR]})

    through, off = answer["trips"]
    assert [leg["mode"] for leg in through] == ["walk", "metro", "walk", "bus", "walk"]
    assert through[1]["color"] == "#ff0000" and through[1]["path"][0] == pytest.approx(A)
    texts = [view.text(Message(**leg["text"])) for leg in through]
    assert texts[0] == "Пешком 3 мин"
    assert texts[1] == "Метро 1: от «Альфа» до «Бета», ожидание 2 мин, в пути 7 мин"
    assert texts[3] == "Автобус 100: от «Бета» до «Дельта», ожидание 10 мин, в пути 6 мин"
    assert texts[4] == "Пешком меньше минуты"
    assert off == []


@pytest.mark.parametrize(("origin", "target"), [(A, B), (A, D), (C, D)])
def test_the_trip_labels_add_up_to_the_planned_travel_minutes(runtime, origin, target):
    view = view_of(runtime)

    (legs,) = view.query("travel-time", "trip", {"points": [origin, target]})["trips"]

    planned = view.travel("public", [Point(*origin), Point(*target)]).time_min[0][1]
    labels = [leg["text"]["params"] for leg in legs]
    assert sum(label.get("wait", 0) + label["minutes"] for label in labels) == planned


def test_a_diameter_train_is_named_mcd_and_not_metro(tmp_path, monkeypatch):
    diameter = {**METRO["patterns"][0], "line": "D1"}
    metro = {**METRO, "lines": {**METRO["lines"], "D1": ["МЦД-1", "#f6a600"]}, "patterns": [diameter]}
    view = view_of(make_runtime(tmp_path, monkeypatch, metro=metro))

    (legs,) = view.query("travel-time", "trip", {"points": [A, B]})["trips"]

    assert legs[1]["mode"] == "mcd"
    assert view.text(Message(**legs[1]["text"])).startswith("МЦД D1: от «Альфа» до «Бета»")


def test_the_plugin_names_its_data_sources_and_their_licenses(runtime):
    view = view_of(runtime)

    answer = view.query("travel-time", "trip", {"points": [A, B]})

    attribution = view.text(Message(**answer["attribution"]))
    description = view.text(message("travel-transit", "description"))
    assert view.text(message("travel-transit", "title")) == "Общественный транспорт"
    for text in (attribution, description):
        assert "OpenStreetMap" in text and "ODbL 1.0" in text
        assert "Портал открытых данных Москвы" in text and "CC BY 4.0" in text
    assert "60661-60666" in attribution and "https://data.mos.ru/" in attribution
    assert "OpenStreetMap" not in str(MANIFEST.settings)


def test_a_trip_outside_the_coordinate_range_is_refused(runtime):
    with pytest.raises(ValueError) as refused:
        view_of(runtime).query("travel-time", "trip", {"points": [A, (95.0, 37.6)]})

    assert refused.value.args[0].key == "kernel.query.args"


def truncated(folder):
    path = write(folder) / "metro.json.gz"
    path.write_bytes(path.read_bytes()[: path.stat().st_size // 2])


DAMAGED = {
    "missing": lambda folder: None,
    "not gzip": lambda folder: (write(folder) / "metro.json.gz").write_bytes(b"not gzip"),
    "truncated": truncated,
    "wrong shape": lambda folder: write(folder, metro={"lines": {}}),
}


@pytest.mark.parametrize("damage", DAMAGED.values(), ids=DAMAGED.keys())
def test_without_readable_data_the_plugin_is_off_with_a_reason_and_the_next_provider_plans(
    tmp_path, monkeypatch, damage
):
    damage(tmp_path / "data" / "transit" / "broken")
    runtime = make_runtime(tmp_path, monkeypatch, {"data": "transit/broken"})
    with_fallback = ("travel-transit", "toy-public", *TOYS_ONLY)

    status = runtime.registry(with_fallback).statuses["travel-transit"]
    outcome = computed(runtime, with_fallback)

    assert not status.enabled and status.reasons[0].key == "kernel.plugin.failed"
    assert outcome.plan.notes[0] == status.reasons[0]
    by_profile = first_stage([A, B, C, D, FAR])[0]
    visits = outcome.evaluation.routes["e1"].visits
    assert [visit.travel_min for visit in visits] == [by_profile[k, k + 1] for k in range(4)]
