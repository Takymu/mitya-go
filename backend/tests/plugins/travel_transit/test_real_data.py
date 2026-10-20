from pathlib import Path

import numpy as np
import pytest
from planner.ingest import store
from planner.kernel.records import Point
from planner.plugins.travel_transit import network
from planner.plugins.travel_transit.transit import Transit

TRANSIT = Path(__file__).parents[4] / "data" / "transit" / "moscow"

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(
        not all((TRANSIT / name).is_file() for name in network.FILES),
        reason="файлы сети data/transit/moscow приходят с ветки work/transit",
    ),
]


def scenario_points(region):
    scenario = store.load(region)
    points = [order.coords for order in scenario.orders] + [scenario.office.coords]
    points += [engineer.start.coords for engineer in scenario.engineers if engineer.start.has_coords]
    return list(dict.fromkeys(points))


def test_real_network_covers_city_scenarios_and_not_the_region():
    net = network.load(TRANSIT)

    metro_lines = {pattern.line for pattern in net.patterns if pattern.mode == "metro"}
    assert "17" not in metro_lines and "16" in metro_lines, "линия 17 открыта после 17.08.2026"
    for region, uncovered in (("demo", 0), ("yugo-vostok", 29)):
        _, covered = net.minutes(scenario_points(region))
        assert (~covered).sum() == uncovered, region


def test_real_network_minutes_are_plausible():
    points = [Point(*place) for place in scenario_points("demo")]

    public = np.array(Transit(TRANSIT).matrix(points, None).time_min)

    off_diagonal = public[~np.eye(len(points), dtype=bool)]
    assert 25 <= np.median(off_diagonal) <= 60
    assert off_diagonal.min() >= 1


def test_real_legs_are_latitude_then_longitude_inside_moscow():
    points = [Point(*place) for place in scenario_points("demo")[:4]]

    lines = Transit(TRANSIT).path(points, None)

    drawn = np.array([point for line in lines if line for point in line])
    assert len(drawn) > 2 * len(points)
    assert ((drawn[:, 0] > 55.0) & (drawn[:, 0] < 56.5) & (drawn[:, 1] > 36.5) & (drawn[:, 1] < 38.5)).all()
