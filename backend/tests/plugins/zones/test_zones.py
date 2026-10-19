import random
import sys
from types import MappingProxyType

import numpy as np
import pytest
from planner.core import zones as legacy
from planner.kernel import KERNEL
from planner.kernel.api import Nodes
from planner.kernel.changes import Put
from planner.kernel.messages import message
from planner.kernel.records import Day, Event, Order, Point
from planner.kernel.terms import LegPrice, ZoneReturn
from planner.kernel.vocabulary import Supports
from planner.plugins.zones import Settings, objective, split_into_zones

from tests.kernel.fakes import FakeView, empty_day
from tests.plugins.stability.kernel import (
    CLOCK,
    DAY,
    DISPATCHER,
    FEATURES,
    OFFICE,
    ORDERS,
    KeepOrFirst,
    StraightLine,
    make_runtime,
    module,
    planned,
    view_of,
)

NODES = Nodes(
    points=(OFFICE, *(order.point for order in ORDERS)),
    order_node=MappingProxyType({order.id: index for index, order in enumerate(ORDERS, start=1)}),
    start_node=MappingProxyType({"e1": 0}),
    travel=MappingProxyType({"car": None}),
)
SERVICES = {"travel": lambda mode, points, orders: StraightLine().matrix(points, None)}
SWITCH, RETURN = 30_000, 500_000


@pytest.mark.parametrize("seed", range(30))
def test_zones_match_the_first_stage_split(seed):
    rng = random.Random(seed)
    lat, lon = ((0.4, 0.7), (0.2, 0.35), (0.12, 0.2))[seed % 3]
    points = [Point(55.7 + rng.uniform(-lat, lat), 37.7 + rng.uniform(-lon, lon)) for _ in range(40)]
    distance = StraightLine().matrix(points, None).distance_m

    assert split_into_zones(distance, Settings()) == legacy.split_into_zones(np.array(distance), 0)


def contributed(day=DAY, **view):
    return tuple(objective(FakeView(records=(day,), day=empty_day(day.id), services=SERVICES, **view), NODES))


def test_a_zone_switch_is_priced_on_every_leg_between_zones_and_a_return_once_per_return():
    near, far = (0, 0, 0), (SWITCH, SWITCH)
    matrix = (near + far, near + far, near + far, (SWITCH,) * 3 + (0, 0), (SWITCH,) * 3 + (0, 0))

    assert contributed() == (LegPrice("km", matrix), ZoneReturn((0, 0, 0, 1, 1), "km", RETURN))


@pytest.mark.parametrize("office", [None, "Офис", {"lat": 95.0, "lon": 37.7}, {"lat": "север"}])
def test_without_a_usable_office_there_are_no_zones(office):
    assert contributed(day=Day(id="d1", date="2026-10-19", fields={"office": office})) == ()


def test_a_district_within_one_zone_adds_nothing():
    assert contributed(settings={"remote_km": 100.0}) == ()


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    return make_runtime(tmp_path, monkeypatch, ("zones",))


def zone_of_order(outcome):
    zone_of_node = outcome.instance.zone_return.zone_of_node
    return {spec.id: zone_of_node[spec.node] for spec in outcome.instance.orders}


def test_a_remote_zone_does_not_split_when_the_order_linking_it_leaves_the_pool(runtime):
    east_north = {"r1": (30, 0), "r2": (40, 12), "r3": (50, 24)}
    linked = [Order(id=id, point=Point(OFFICE.lat + n / 111, OFFICE.lon + e / 63)) for id, (e, n) in east_north.items()]
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.import", [Put(order) for order in linked], CLOCK)
    _, base = planned(runtime)
    cancelled = Event(id="cancel-r2", at=0, kind="order-cancelled", data={"order_id": "r2"})

    outcome, _ = planned(runtime, events=(cancelled,), base=base)

    assert "r2" not in zone_of_order(outcome)
    assert zone_of_order(outcome)["r1"] == zone_of_order(outcome)["r3"]


def test_an_engine_without_zone_return_gets_the_switch_price_and_the_plan_a_note(tmp_path, monkeypatch):
    features = FEATURES - {"zone-return"}
    plain = module(
        "toy-plain",
        lambda api: api.add("engine", KeepOrFirst()),
        provides=("engine",),
        supports=Supports(features=features),
    )
    monkeypatch.setitem(sys.modules, plain.__name__, plain)
    runtime = make_runtime(tmp_path, monkeypatch, ("zones",), engine="toy-plain")

    outcome, _ = planned(runtime)

    assert outcome.instance.zone_return is None
    assert [leg.tier for leg in outcome.instance.legs] == ["km"]
    dropped = message(KERNEL, "engine.dropped", plugin="zones", feature="zone-return", engine="toy-plain")
    assert dropped in outcome.plan.notes


def test_a_day_through_the_kernel_prices_switches_and_returns(runtime):
    outcome, _ = planned(runtime)
    zigzag = view_of(runtime).evaluate({"e1": ("o1", "o3", "o2", "o4")})

    assert outcome.instance.zone_return.zone_of_node == (0, 0, 0, 0, 1, 1)
    assert outcome.evaluation.cost["km"] == SWITCH
    assert zigzag.cost["km"] == 3 * SWITCH + 2 * RETURN


def test_the_plan_counts_and_explains_the_zone_switches_and_returns_it_pays_for(runtime):
    view = view_of(runtime)
    zigzag = view.evaluate({"e1": ("o1", "o3", "o2", "o4")})
    grouped = view.evaluate({"e1": ("o1", "o2", "o3", "o4")})

    assert counts(zigzag) == {"zones.switches": 3, "zones.returns": 2}
    assert counts(grouped) == {"zones.switches": 1, "zones.returns": 0}
    assert [(line.engineer_id, view.text(line.message)) for line in view.explain(zigzag)] == [
        ("e1", "Переездов между зонами: 3"),
        ("e1", "Возвратов в покинутую зону: 2"),
    ]
    assert [view.text(line.message) for line in view.explain(grouped)] == ["Переездов между зонами: 1"]


def counts(evaluation):
    return {metric.key: metric.value for metric in evaluation.metrics if metric.key.startswith("zones.")}
