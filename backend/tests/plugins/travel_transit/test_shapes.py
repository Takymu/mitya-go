from dataclasses import replace
from types import SimpleNamespace

import httpx
import pytest
from planner.kernel.records import Point
from planner.kernel.runtime import day
from planner.plugins.travel_transit import network
from planner.plugins.travel_transit.network import Leg
from planner.plugins.travel_transit.transit import Transit, trip_legs

from tests.plugins.travel_roads.kernel import FakeOsrm
from tests.plugins.travel_transit.test_travel_transit import computed, make_runtime, view_of
from tests.plugins.travel_transit.world import A, B, D, GROUND, M, METRO, at


def display(tmp_path, monkeypatch, legs, enabled=True):
    monkeypatch.setattr(network, "load", lambda folder: SimpleNamespace(trip=lambda origin, target: legs))
    transit = Transit(tmp_path / "data", tmp_path / "cache")
    return transit.legs((A, D), SimpleNamespace(settings={"external_shapes": enabled}))[0]


@pytest.mark.parametrize(("mode", "profile", "source"), [("walk", "foot", "routed-foot"), ("bus", "car", "road"), ("tram", "car", "road")])
def test_display_routes_every_intermediate_point_and_retains_the_model(tmp_path, monkeypatch, mode, profile, source):
    server = FakeOsrm()
    monkeypatch.setattr(httpx, "get", server)
    leg = Leg(mode, 7.0, [A, A, M, D], wait_min=3.0, line="100")

    [drawn] = display(tmp_path, monkeypatch, [leg])

    assert drawn == replace(leg, path=drawn.path, path_source=source)
    assert len(drawn.path) > len(leg.path)
    assert len(server.urls) == 1
    assert server.urls[0].startswith(f"https://routing.openstreetmap.de/routed-{profile}/route/v1/driving/")
    assert server.urls[0].endswith(";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in [A, M, D]))
    [answer] = trip_legs([drawn])
    assert answer.estimated is False and answer.path_source == source
    assert answer.text == trip_legs([leg])[0].text


def test_access_transfer_and_egress_walks_are_routed_individually(tmp_path, monkeypatch):
    server = FakeOsrm()
    monkeypatch.setattr(httpx, "get", server)
    legs = [
        Leg("walk", 2.0, [at(-0.2), A]),
        Leg("metro", 10.0, [A, B], path_source="line"),
        Leg("walk", 3.0, [B, at(4.5, 0.1), at(4.5, 0.2)]),
        Leg("bus", 6.0, [at(4.5, 0.2), M, D]),
        Leg("walk", 2.0, [D, at(4.5, 6.2)]),
    ]

    drawn = display(tmp_path, monkeypatch, legs)

    assert [leg.path_source for leg in drawn] == ["routed-foot", "line", "routed-foot", "road", "routed-foot"]
    assert len(server.urls) == 4
    assert sum("routed-foot" in url for url in server.urls) == 3
    assert drawn[1] == legs[1]


@pytest.mark.parametrize("mode", ["metro", "mcd", "bus", "tram"])
def test_an_existing_line_shape_is_preserved(tmp_path, monkeypatch, mode):
    server = FakeOsrm()
    monkeypatch.setattr(httpx, "get", server)
    leg = Leg(mode, 7.0, [A, M, D], path_source="line")

    assert display(tmp_path, monkeypatch, [leg]) == [leg]
    assert trip_legs([leg])[0].estimated is False
    assert server.urls == []


@pytest.mark.parametrize("mode", ["bus", "tram"])
def test_ground_line_shapes_from_the_data_replace_stop_chords(tmp_path, monkeypatch, mode):
    shape = [B, at(5.0, 1.5), M, at(4.0, 4.5), D]
    pattern = {**GROUND["patterns"][0], "mode": mode, "shape": shape}
    graph = network.Network(METRO, {**GROUND, "patterns": [pattern]})
    legs = graph.trip(B, D)
    ride = next(leg for leg in legs if leg.mode == mode)
    server = FakeOsrm()
    monkeypatch.setattr(httpx, "get", server)

    drawn = display(tmp_path, monkeypatch, legs)

    assert ride.path == pytest.approx(shape)
    assert ride.path_source == "line"
    assert drawn == legs
    assert server.urls == []
    assert graph.minutes([B, D])[0] == pytest.approx(network.Network(METRO, GROUND).minutes([B, D])[0])


@pytest.mark.parametrize("failure", ["timeout", "http", "malformed", "offline"])
def test_failed_or_offline_shapes_remain_estimated(tmp_path, monkeypatch, failure):
    calls = []

    def failed(url, params, timeout):
        calls.append(url)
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
    leg = Leg("walk", 7.0, [A, M, D])

    drawn = display(tmp_path, monkeypatch, [leg], enabled=failure != "offline")

    assert drawn == [leg]
    assert trip_legs(drawn)[0].estimated is True
    assert trip_legs(drawn)[0].path_source == "estimated"
    assert len(calls) == (0 if failure == "offline" else 1)


@pytest.mark.parametrize("mode", ["walk", "bus", "tram"])
def test_estimated_paths_keep_their_provenance_through_runtime_and_warming(tmp_path, monkeypatch, mode):
    from planner import warm_shapes

    runtime = make_runtime(tmp_path, monkeypatch, {"external_shapes": True})
    leg = Leg(mode, 7.0, [A, M, D])
    monkeypatch.setattr(network.Network, "trip", lambda self, origin, target: [leg])
    monkeypatch.setattr(
        "planner.plugins.travel_transit.transit.osrm_route_shape", lambda *args: None
    )
    view = view_of(runtime)

    lines, flags = view.traced("public", [Point(*A), Point(*D)])

    assert lines == (tuple(leg.path),)
    assert flags == (True,)
    request = day.PlanRequest(day_id=view.day.day_id, actor=view.actor, params=view.params)
    plan = day.commit(runtime, request, computed(runtime))
    count, missing = warm_shapes._trace(runtime, plan)
    assert count > 0 and missing == count


def test_confirmed_paths_remain_confirmed_through_runtime(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch)
    leg = Leg("metro", 7.0, [A, M, D], path_source="line")
    monkeypatch.setattr(network, "load", lambda folder: SimpleNamespace(trip=lambda origin, target: [leg]))

    lines, flags = view_of(runtime).traced("public", [Point(*A), Point(*D)])

    assert lines == (tuple(leg.path),)
    assert flags == (False,)


def test_long_legs_route_all_waypoints_in_overlapping_batches_and_use_disk_cache(tmp_path, monkeypatch):
    server = FakeOsrm()
    monkeypatch.setattr(httpx, "get", server)
    points = [at(index * 0.1) for index in range(28)]
    leg = Leg("walk", 30.0, points)

    first = display(tmp_path, monkeypatch, [leg])
    second = display(tmp_path, monkeypatch, [leg])

    assert first == second and first[0].path_source == "routed-foot"
    assert len(server.urls) == 2
    assert server.urls[0].endswith(";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in points[:25]))
    assert server.urls[1].endswith(";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in points[24:]))


def test_shape_queries_leave_plans_times_and_distances_unchanged(tmp_path, monkeypatch):
    server = FakeOsrm()
    monkeypatch.setattr(httpx, "get", server)
    runtime = make_runtime(tmp_path, monkeypatch, {"external_shapes": True})
    view = view_of(runtime)
    points = [Point(*A), Point(*D)]
    matrix = view.travel("public", points)
    before = computed(runtime)
    assert server.urls == []

    answer = view.query("travel-time", "trip", {"points": [A, D]})
    view.path("public", points)

    assert any("routed-car" in url for url in server.urls)
    assert len(server.urls) == 1
    assert answer["trips"][0][1]["path_source"] == "line"
    assert answer["trips"][0][3]["path_source"] == "road"
    assert view.travel("public", points) == matrix
    assert computed(runtime).evaluation == before.evaluation
