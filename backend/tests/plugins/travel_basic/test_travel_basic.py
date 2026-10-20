import threading

import httpx
import numpy as np
import pytest
from planner.core.models import Transport
from planner.core.travel import TravelModel
from planner.kernel.messages import message
from planner.kernel.records import Point
from planner.kernel.runtime import commands, day

from tests.plugins.travel_roads.kernel import DAY, DISPATCHER, demo_points, make_runtime, view_of
from tests.plugins.travel_roads.kernel import FakeOsrm


def rows(matrix):
    return tuple(tuple(int(value) for value in row) for row in matrix)


@pytest.mark.parametrize("mode", [Transport.FOOT, Transport.BIKE, Transport.PUBLIC])
def test_the_demo_matrix_on_foot_by_bike_and_by_public_transport_equals_the_first_stage_estimate(tmp_path, monkeypatch, mode):
    places = demo_points()
    expected = TravelModel(places)

    matrix = view_of(make_runtime(tmp_path, monkeypatch)).travel(mode.value, [Point(*place) for place in places])

    assert matrix.time_min == rows(expected.time_min(mode))
    assert matrix.distance_m == rows(expected.distance_m())


def test_the_reference_describes_walking_cycling_and_public_transport_speeds(tmp_path, monkeypatch):
    text = commands.ask(make_runtime(tmp_path, monkeypatch), "travel-basic.describe", {}, DISPATCHER)

    assert [line.split(", ")[0] for line in text.splitlines()] == [
        "Пешком: надбавка 0 мин",
        "На велосипеде: надбавка 2 мин",
        "На общественном транспорте: надбавка 12 мин",
    ]
    assert text.splitlines()[2].endswith(
        "0-3: 14, 3-15: 20, 15+: 45; расстояние по прямой с коэффициентом извилистости"
    )


def test_each_calculation_notes_the_estimate_once_even_when_it_shares_the_cancel_flag(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch)
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=day.params_for(runtime, ()))
    cancel = threading.Event()

    first, second = (day.compute(runtime, request, cancel).plan.notes for _ in range(2))

    estimates = [message("travel-basic", "estimate", mode="bike"), message("travel-basic", "estimate", mode="foot")]
    assert sorted(first, key=str) == sorted(second, key=str) == estimates


def test_the_estimate_note_reads_as_an_estimate_by_speed(tmp_path, monkeypatch):
    view = view_of(make_runtime(tmp_path, monkeypatch))

    text = view.text(message("travel-basic", "estimate", mode="bike"))

    assert text.startswith("Время на велосипеде оценено по средней скорости")


@pytest.mark.parametrize("mode", ["foot", "bike"])
def test_external_shapes_draw_streets_without_changing_travel_estimates(tmp_path, monkeypatch, mode):
    server = FakeOsrm()
    monkeypatch.setattr(httpx, "get", server)
    points = [Point(55.75, 37.60), Point(55.76, 37.62), Point(55.77, 37.64)]
    view = view_of(make_runtime(tmp_path, monkeypatch, {"travel-basic": {"external_shapes": True}}))

    before = view.travel(mode, points)
    assert server.urls == []
    lines, estimated = view.traced(mode, points)

    np.testing.assert_allclose(lines, (
        ((55.75, 37.60), (55.755, 37.61), (55.76, 37.62)),
        ((55.76, 37.62), (55.765, 37.63), (55.77, 37.64)),
    ))
    assert estimated == (False, False)
    assert len(server.urls) == 1
    assert server.urls[0].startswith(f"https://routing.openstreetmap.de/routed-{mode}/route/v1/driving/")
    assert view.travel(mode, points) == before


def test_external_shapes_use_persistent_cache_separated_by_profile(tmp_path, monkeypatch):
    server = FakeOsrm()
    monkeypatch.setattr(httpx, "get", server)
    points = [Point(55.75, 37.60), Point(55.76, 37.62)]
    settings = {"travel-basic": {"external_shapes": True}}
    cache_dir = tmp_path / "cache"
    first = view_of(make_runtime(tmp_path / "first", monkeypatch, settings, cache_dir=cache_dir))
    expected = first.traced("bike", points)
    second = view_of(make_runtime(tmp_path / "second", monkeypatch, settings, cache_dir=cache_dir))

    assert second.traced("bike", points) == expected
    assert len(server.urls) == 1
    second.traced("foot", points)
    assert len(server.urls) == 2


@pytest.mark.parametrize("failure", ["timeout", "http", "malformed"])
def test_external_shape_failure_keeps_the_estimated_straight_line(tmp_path, monkeypatch, failure):
    def failed(url, params, timeout):
        assert params == {"overview": "full", "geometries": "geojson", "steps": "true", "continue_straight": "false"}
        assert timeout == 2.0
        if failure == "timeout":
            raise httpx.ReadTimeout("unavailable")
        return httpx.Response(
            503 if failure == "http" else 200,
            json={"code": "Ok", "routes": []},
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(httpx, "get", failed)
    points = [Point(55.75, 37.60), Point(55.76, 37.62)]
    view = view_of(make_runtime(tmp_path, monkeypatch, {"travel-basic": {"external_shapes": True}}))

    assert view.traced("bike", points) == ((((55.75, 37.60), (55.76, 37.62)),), (True,))


@pytest.mark.parametrize("settings", [{}, {"travel-basic": {"external_shapes": False}}])
def test_external_shapes_are_optional_and_default_off_in_tests(tmp_path, monkeypatch, settings):
    server = FakeOsrm()
    monkeypatch.setattr(httpx, "get", server)
    points = [Point(55.75, 37.60), Point(55.76, 37.62)]

    view = view_of(make_runtime(tmp_path, monkeypatch, settings))
    assert view.traced("bike", points)[1] == (True,)

    assert server.urls == []
