import numpy as np
import pytest
from planner.plugins.travel_transit import network

from tests.plugins.travel_transit.world import (
    GROUND,
    METRO,
    POINTS,
    A,
    B,
    C,
    D,
    FAR,
    M,
    at,
)


@pytest.fixture
def tiny():
    return network.Network(METRO, GROUND)


def test_metro_trip_is_entry_wait_ride_and_exit(tiny):
    """3 мин вход, 1,5 мин ожидание при интервале 3 мин, 4,5 км при 36 км/ч, 2 мин выход."""
    minutes, _ = tiny.minutes(POINTS)

    assert minutes[0, 1] == pytest.approx(3 + 1.5 + 7.5 + 2, abs=0.01)
    assert minutes[0, 2] == pytest.approx(3 + 1.5 + 15 + 2, abs=0.01)
    assert minutes[2, 0] == pytest.approx(minutes[0, 2], abs=0.01)


def test_bus_wait_is_capped_and_runs_one_way(tiny):
    """Интервал 30 мин даёт ожидание 10 мин, не 15; обратно автобус не идёт, остаётся пешком."""
    minutes, _ = tiny.minutes(POINTS)

    assert minutes[0, 3] == pytest.approx(14 + 10 + 6, abs=0.01)
    assert minutes[3, 0] == pytest.approx(network.walk_minutes(network.haversine_km(*D, *A)))


def test_transfer_adds_its_time_minute_and_new_wait(tiny):
    minutes, _ = tiny.minutes(POINTS)

    transfer = 120 / 60 + network.TRANSFER_EXTRA_MIN
    assert minutes[0, 4] == pytest.approx(3 + 1.5 + 7.5 + transfer + 1.5 + 10 + 2, abs=0.01)


def test_short_hop_is_walked_with_the_engineers_formula(tiny):
    minutes, _ = tiny.minutes([A, at(0.3)])

    assert minutes[0, 1] == pytest.approx(0.3 * 1.74 / 4.5 * 60, rel=1e-3)


def test_point_without_stop_nearby_is_not_covered(tiny):
    _, covered = tiny.minutes(POINTS)

    assert covered.tolist() == [True, True, True, True, True, False]


def test_query_points_cannot_connect_disconnected_lines():
    coords = [at(0), at(8), at(10), at(18)]
    metro = {
        "lines": {"1": ["Первая", "#ff0000"], "2": ["Вторая", "#00ff00"]},
        "stations": [[str(index), str(index), *point] for index, point in enumerate(coords)],
        "patterns": [
            {
                "line": str(index + 1),
                "speed_kmh": 36.0,
                "stations": [start, start + 1],
                "dist_m": [0, 8000],
                "shape": coords[start : start + 2],
            }
            for index, start in enumerate((0, 2))
        ],
        "transfers": [],
    }
    graph = network.Network(metro, {"stops": [], "patterns": []})
    origin, destination = coords[0], coords[-1]
    pair, _ = graph.minutes([origin, destination])

    expanded, covered = graph.minutes([origin, destination, at(9)])
    legs = graph.trip(origin, destination)

    assert covered.tolist() == [True, True, True]
    assert expanded[:2, :2] == pytest.approx(pair)
    assert expanded[0, 1] == pytest.approx(sum(leg.minutes + leg.wait_min for leg in legs))


def test_trip_legs_follow_shape_and_stops_and_add_up(tiny):
    legs = tiny.trip(A, D)

    assert [leg.mode for leg in legs] == ["walk", "metro", "walk", "bus", "walk"]
    metro, bus = legs[1], legs[3]
    assert (metro.line, metro.board, metro.alight, metro.wait_min) == ("1", "Альфа", "Бета", 1.5)
    assert metro.path[0] == pytest.approx(A) and metro.path[-1] == pytest.approx(B)
    assert any(point == pytest.approx(at(2)) for point in metro.path)
    assert np.allclose(bus.path, [B, M, D])
    assert (bus.board, bus.alight, bus.wait_min) == ("Бета", "Дельта", 10.0)
    minutes, _ = tiny.minutes([A, D])
    assert sum(leg.minutes + leg.wait_min for leg in legs) == pytest.approx(minutes[0, 1], abs=0.01)


def test_trip_is_none_outside_coverage_and_a_walk_when_close(tiny):
    assert tiny.trip(A, FAR) is None
    [leg] = tiny.trip(A, at(0.3))
    assert leg.mode == "walk" and leg.path == [A, at(0.3)]


def test_reverse_metro_leg_runs_backwards_along_the_shape(tiny):
    metro = next(leg for leg in tiny.trip(C, A) if leg.mode == "metro")

    assert metro.path[0] == pytest.approx(C) and metro.path[-1] == pytest.approx(A)


def test_ring_line_closes_without_an_extra_wait():
    """Кольцо A-B-C-X-A: из X в B через шов кольца без высадки, 1 км и 4,5 км по 36 км/ч."""
    x = at(0, -1)
    ring = {
        "lines": {"5": ["Кольцевая", "#8b4513"]},
        "stations": [["a", "Альфа", *A], ["b", "Бета", *B], ["c", "Гамма", *C], ["x", "Икс", *x]],
        "patterns": [
            {
                "line": "5",
                "speed_kmh": 36.0,
                "stations": [0, 1, 2, 3, 0],
                "dist_m": [0, 4500, 9000, 13500, 14500],
                "shape": [list(A), list(B), list(C), list(x), list(A)],
            }
        ],
        "transfers": [],
    }

    minutes, _ = network.Network(ring, {"stops": [], "patterns": []}).minutes([x, B])

    assert minutes[0, 1] == pytest.approx(3 + 1.5 + 1 / 36 * 60 + 7.5 + 2, abs=0.01)


def test_ring_trip_crosses_the_seam_along_the_closing_stretch():
    """Кольцо A-B-C-X-A: из X в A по последнему перегону, а не назад через C и B."""
    b, c, x = at(3), at(3, -1), at(0, -1)
    ring = {
        "lines": {"5": ["Кольцевая", "#8b4513"]},
        "stations": [["a", "Альфа", *A], ["b", "Бета", *b], ["c", "Гамма", *c], ["x", "Икс", *x]],
        "patterns": [
            {
                "line": "5",
                "speed_kmh": 36.0,
                "stations": [0, 1, 2, 3, 0],
                "dist_m": [0, 3000, 4000, 7000, 8000],
                "shape": [list(A), list(b), list(c), list(x), list(A)],
            }
        ],
        "transfers": [],
    }

    legs = network.Network(ring, {"stops": [], "patterns": []}).trip(x, A)

    metro = next(leg for leg in legs if leg.mode == "metro")
    assert (metro.board, metro.alight) == ("Икс", "Альфа")
    assert metro.path[0] == pytest.approx(x) and metro.path[-1] == pytest.approx(A)
    assert all(lon == pytest.approx(A[1]) for _, lon in metro.path)
