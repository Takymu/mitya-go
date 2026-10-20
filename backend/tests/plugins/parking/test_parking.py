import json
import math
import random
import statistics
import sys
import time
import types
from dataclasses import dataclass, replace
from functools import cache
from pathlib import Path

import pytest
import yaml
from planner.kernel.api import StartPoint
from planner.kernel.changes import Actor, Put
from planner.kernel.manifest import Manifest
from planner.kernel.messages import message
from planner.kernel.records import Day, Engineer, Order, Point, Vehicle
from planner.kernel.runtime import commands, day, loader
from planner.kernel.runtime.read.plan import read as read_plan
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime, open_view
from planner.kernel.settings import Layer
from planner.kernel.terms import DropPrice
from planner.kernel.views import PlanArgs
from planner.kernel.vocabulary import Solution, Supports, TravelMatrix
from planner.plugins.parking.records import candidates, load_config, load_parkings

DATA = Path(__file__).parents[4] / "data"
DAY = Day(id="d1", date="2026-10-19")
CLOCK = "2026-10-19T08:00:00+03:00"
DISPATCHER = Actor(kind="session", id="s1")
DEPOT = Point(55.70, 37.50)
NEAR_KREMLIN = Point(55.7558, 37.6176)
NEAR_LUBYANKA = Point(55.7590, 37.6300)
ORDERS = (
    Order(id="o1", point=NEAR_KREMLIN),
    Order(id="o2", point=NEAR_KREMLIN),
    Order(id="o3", point=NEAR_LUBYANKA, fields={"window_start": 480, "window_end": 540}),
)
ENGINEERS = (Engineer(id="e1", name="Иванов", mode="car"),)
TOYS_ONLY = ("toy-start", "toy-travel", "toy-duration", "toy-coverage", "toy-engine")
PLUGINS = (*TOYS_ONLY, "parking")


def metres(a, b):
    return round(math.dist((a.lat * 111_000, a.lon * 63_000), (b.lat * 111_000, b.lon * 63_000)))


@dataclass(frozen=True)
class StraightLine:
    def matrix(self, points, view):
        distance = tuple(tuple(metres(a, b) for b in points) for a in points)
        return TravelMatrix(
            time_min=tuple(tuple(math.ceil(m / 500) for m in row) for row in distance), distance_m=distance
        )

    def path(self, points, view):
        return None


@dataclass(frozen=True)
class OneRoute:
    def solve(self, instance, progress, view):
        return Solution(instance_id=instance.id, routes={"e1": tuple(order.id for order in instance.orders)})


def module(plugin_id, register, **fields):
    plugin = types.ModuleType(f"planner.plugins.{plugin_id.replace('-', '_')}")
    plugin.MANIFEST = Manifest(id=plugin_id, version="1.0.0", contract="1.0", **fields)
    plugin.register = register
    return plugin


TOYS = (
    module(
        "toy-start", lambda api: api.add("start-point", lambda e, view: StartPoint(DEPOT)), provides=("start-point",)
    ),
    module(
        "toy-travel",
        lambda api: [api.add("travel-time", StraightLine(), key=mode) for mode in ("car", "foot")],
        provides=("travel-time:car", "travel-time:foot"),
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


def make_runtime(tmp_path, monkeypatch, settings, engineers=ENGINEERS):
    for plugin in TOYS:
        monkeypatch.setitem(sys.modules, plugin.__name__, plugin)
    deployer = Layer(name="deployer", plugins=PLUGINS, settings={"parking": settings})
    registry = cache(lambda plugins: loader.load(plugins, deployer, DATA, tmp_path / "cache"))
    store = open_store(tmp_path / "store", registry(PLUGINS).record_types())
    store.apply(DAY.id, DISPATCHER, "kernel.import", [Put(DAY), *map(Put, engineers), *map(Put, ORDERS)], CLOCK)
    return Runtime(store=store, registry=registry, deployer=deployer, clock=lambda: CLOCK)


def view_of(runtime, plugins=PLUGINS):
    params = day.params_for(runtime, (Layer(name="plan", plugins=plugins),))
    return open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, 0), params)


@pytest.fixture
def street_only(tmp_path, monkeypatch):
    return make_runtime(tmp_path, monkeypatch, {"lot_spread_s": 0.0})


def added_minutes(view):
    points = (DEPOT, *(order.point for order in ORDERS))
    owners = (None, *(order.id for order in ORDERS))
    bare = StraightLine().matrix(points, view).time_min
    full = view.travel("car", points, owners).time_min
    return [[a - b for a, b in zip(row, base)] for row, base in zip(full, bare)]


def test_parking_adds_expected_minutes_at_order_nodes_only_when_the_car_moves(street_only):
    added = added_minutes(view_of(street_only))

    assert added == [
        [0, 11, 11, 9],
        [4, 0, 0, 13],
        [4, 0, 0, 13],
        [4, 15, 15, 0],
    ]


@pytest.fixture
def spread(tmp_path, monkeypatch):
    return make_runtime(tmp_path, monkeypatch, {})


def sampled(view, point, at, seeds=range(4000)):
    return [view.arrival("car", point, at, seed) for seed in seeds]


def test_simulated_search_averages_to_the_planned_minutes(street_only):
    outcomes = sampled(view_of(street_only), NEAR_KREMLIN, 12 * 60 + 10)

    assert statistics.fmean(outcome.arrive_min for outcome in outcomes) == pytest.approx(10.516, abs=0.15)
    assert {outcome.arrive_min for outcome in outcomes} == {7, 10, 13, 16}


def test_with_spread_between_lots_plan_and_simulation_still_agree(spread):
    view = view_of(spread)
    planned = added_minutes(view)[0][1]

    mean = statistics.fmean(outcome.arrive_min for outcome in sampled(view, NEAR_KREMLIN, 12 * 60))

    assert abs(mean - planned) <= 0.6


def test_a_sample_is_repeatable_and_names_every_place_it_tried(street_only):
    view = view_of(street_only)
    outcomes = sampled(view, NEAR_KREMLIN, 600, range(50))

    assert outcomes == sampled(view, NEAR_KREMLIN, 600, range(50))
    assert all(outcome.park == outcome.tried[-1] for outcome in outcomes)
    assert {len(outcome.tried) for outcome in outcomes} == {1, 2, 3, 4}


def computed(runtime, plugins):
    params = day.params_for(runtime, (Layer(name="plan", plugins=plugins),))
    return day.compute(runtime, day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params))


def test_the_computed_plan_reaches_each_new_address_later_by_the_parking_minutes(street_only):
    without = computed(street_only, TOYS_ONLY).evaluation.routes["e1"].visits
    parked = computed(street_only, PLUGINS).evaluation.routes["e1"].visits

    assert [visit.order_id for visit in parked] == ["o1", "o2", "o3"]
    assert [b.travel_min - a.travel_min for a, b in zip(without, parked)] == [11, 0, 13]


def test_explanations_name_the_search_and_the_walk_in_the_dispatcher_language(street_only):
    view = view_of(street_only)
    evaluation = computed(street_only, PLUGINS).evaluation

    lines = [line for line in view.explain(evaluation) if line.message.key.startswith("parking.")]

    assert [(line.order_id, line.topic) for line in lines] == [("o1", "travel"), ("o3", "travel")]
    assert view.text(lines[0].message) == "Парковка у адреса: около 7 мин поиска и 4 мин пешком"


def test_listed_lots_near_the_address_are_tried_before_the_street(tmp_path, monkeypatch):
    lots = tmp_path / "lots.json"
    lots.write_text(json.dumps({"parkings": [{"id": "lot-1", "lat": 55.7565, "lon": 37.6176, "slots": 40}]}))
    runtime = make_runtime(tmp_path, monkeypatch, {"parkings": str(lots)})

    outcome = view_of(runtime).arrival("car", NEAR_KREMLIN, 600, 1)

    assert outcome.tried[0] == Point(55.7565, 37.6176)


def test_a_broken_parking_list_disables_the_plugin_and_planning_goes_on(tmp_path, monkeypatch):
    lots = tmp_path / "lots.json"
    lots.write_text(json.dumps({"parkings": [{"id": "lot-1", "lat": 95.0, "lon": 37.6, "slots": 40}]}))
    runtime = make_runtime(tmp_path, monkeypatch, {"parkings": str(lots)})

    status = runtime.registry(PLUGINS).statuses["parking"]

    assert not status.enabled and status.reasons[0].key == "kernel.plugin.failed"
    assert computed(runtime, PLUGINS).evaluation.unassigned == ()


def timed(action):
    started = time.perf_counter()
    action()
    return time.perf_counter() - started


def test_a_long_parking_list_is_scanned_once_per_address(tmp_path, monkeypatch):
    rng = random.Random(7)
    lots = tmp_path / "lots.json"
    spots = [
        {
            "id": f"lot-{k}",
            "lat": 55.75 + rng.uniform(-0.1, 0.1),
            "lon": 37.62 + rng.uniform(-0.15, 0.15),
            "slots": 20,
        }
        for k in range(20_000)
    ]
    lots.write_text(json.dumps({"parkings": spots}))
    view = view_of(make_runtime(tmp_path, monkeypatch, {"parkings": str(lots)}))
    points = (DEPOT, *(order.point for order in ORDERS))
    owners = (None, *(order.id for order in ORDERS))
    matrix = lambda: view.travel("car", points, owners)

    first, again = timed(matrix), timed(matrix)

    assert again < first / 10


def changed_config(change):
    raw = yaml.safe_load((DATA / "config" / "parking.yaml").read_text(encoding="utf-8"))
    change(raw, raw["zones"][0])
    return raw


@pytest.mark.parametrize(
    "change",
    [
        lambda raw, zone: raw.update(walk_detour=-1.3),
        lambda raw, zone: raw.update(walk_detour=0.5),
        lambda raw, zone: raw.update(max_walk_m=-500),
        lambda raw, zone: raw.update(street_slots=0),
        lambda raw, zone: zone.update(occupancy={"08:00": 0.9}),
        lambda raw, zone: zone.update(occupancy={"00:00": 1.2}),
    ],
    ids=[
        "negative-detour",
        "short-detour",
        "negative-walk",
        "no-street-slots",
        "late-profile",
        "share-over-one",
    ],
)
def test_a_broken_parking_config_disables_the_plugin(tmp_path, monkeypatch, change):
    config = tmp_path / "parking.yaml"
    config.write_text(yaml.safe_dump(changed_config(change)), encoding="utf-8")
    runtime = make_runtime(tmp_path, monkeypatch, {"config": str(config), "lot_spread_s": 0.0})

    status = runtime.registry(PLUGINS).statuses["parking"]

    assert not status.enabled and status.reasons[0].key == "kernel.plugin.failed"


def test_the_plugins_page_names_the_plugin(street_only):
    view = view_of(street_only)

    assert view.text(message("parking", "title")) == "Парковка"
    assert view.text(message("parking", "description")) != "parking.description"


def test_the_plan_query_exposes_model_minutes_and_the_simulator_sample(street_only):
    plan = computed(street_only, PLUGINS).plan
    params = plan.params.model_copy(update={"settings": plan.params.settings | {"field-sim": {"seed": 19}}})
    plan = replace(plan, params=params)
    street_only.store.apply(DAY.id, DISPATCHER, "kernel.plan", [Put(plan)], CLOCK)

    answer = commands.ask(street_only, "parking.plan", {"plan_id": plan.id, "at": plan.planned_from}, DISPATCHER)

    assert [visit["order_id"] for visit in answer["visits"]] == ["o1", "o2", "o3"]
    assert {visit["engineer_id"] for visit in answer["visits"]} == {"e1"}
    first = answer["visits"][0]
    assert first["spot"] == {"lat": NEAR_KREMLIN.lat, "lon": NEAR_KREMLIN.lon, "address": ""}
    assert (first["kind"], first["search_minutes"], first["walk_minutes"]) == ("street", 7, 4)
    config = load_config(DATA / "config" / "parking.yaml")
    assert first["walk_m"] == config.zone_at(NEAR_KREMLIN.lat, NEAR_KREMLIN.lon).street_walk_m
    planned = read_plan(street_only, DISPATCHER, PlanArgs(day_id=DAY.id, plan_id=plan.id))
    assert [visit["arrive_at_s"] for visit in answer["visits"]] == [
        visit.arrive * 60 for visit in planned.routes["e1"].visits
    ]
    outcome = view_of(street_only).arrival("car", NEAR_KREMLIN, first["arrive_at_s"] // 60, 19)
    assert first["actual"] == {
        "spot": {"lat": outcome.park.lat, "lon": outcome.park.lon, "address": ""},
        "tried": [{"lat": place.lat, "lon": place.lon, "address": ""} for place in outcome.tried],
        "search_minutes": outcome.arrive_min - outcome.leave_min,
        "walk_minutes": outcome.leave_min,
    }


@pytest.mark.parametrize(
    ("crew", "count"),
    [
        ((Engineer(id="e1", name="Иванов", mode="foot"),), 0),
        ((Engineer(id="e1", name="Иванов", mode="foot", vehicle_id="v1"), Vehicle(id="v1", mode="car")), 3),
    ],
    ids=["on-foot", "fleet-car"],
)
def test_the_plan_query_only_lists_car_visits(tmp_path, monkeypatch, crew, count):
    runtime = make_runtime(tmp_path, monkeypatch, {"lot_spread_s": 0.0}, crew)
    assert commands.ask(runtime, "parking.plan", {"day_id": DAY.id}, DISPATCHER) == {"visits": []}
    plan = computed(runtime, PLUGINS).plan
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.plan", [Put(plan)], CLOCK)

    answer = commands.ask(runtime, "parking.plan", {"plan_id": plan.id, "at": plan.planned_from}, DISPATCHER)

    assert len(answer["visits"]) == count


def test_the_plan_query_uses_a_listed_lot_without_changing_its_coordinates(tmp_path, monkeypatch):
    lots = tmp_path / "lots.json"
    lots.write_text(json.dumps({"parkings": [{"id": "lot-1", "lat": 55.7565, "lon": 37.6176, "slots": 40}]}))
    runtime = make_runtime(tmp_path, monkeypatch, {"parkings": str(lots), "lot_spread_s": 0.0})
    plan = computed(runtime, PLUGINS).plan
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.plan", [Put(plan)], CLOCK)

    first = commands.ask(runtime, "parking.plan", {"plan_id": plan.id, "at": plan.planned_from}, DISPATCHER)["visits"][0]

    assert first["spot"] == {"lat": 55.7565, "lon": 37.6176, "address": ""}
    assert first["kind"] == "lot"
    config = load_config(DATA / "config" / "parking.yaml")
    candidate = next(
        item
        for item in candidates(config, NEAR_KREMLIN.lat, NEAR_KREMLIN.lon, load_parkings(lots))
        if item.parking.id == "lot-1"
    )
    assert first["walk_m"] == candidate.walk_m


@pytest.mark.parametrize(
    ("crew", "lines"),
    [
        (
            (
                Engineer(id="e1", name="Иванов", mode="foot", vehicle_id="v1"),
                Vehicle(id="v1", mode="car"),
            ),
            2,
        ),
        ((Engineer(id="e1", name="Иванов", mode="foot"),), 0),
    ],
    ids=["fleet-car", "on-foot"],
)
def test_parking_lines_follow_the_fleet_car_over_the_own_transport(tmp_path, monkeypatch, crew, lines):
    runtime = make_runtime(tmp_path, monkeypatch, {"lot_spread_s": 0.0}, crew)
    evaluation = computed(runtime, PLUGINS).evaluation

    found = [line for line in view_of(runtime).explain(evaluation) if line.message.key.startswith("parking.")]

    assert len(found) == lines
