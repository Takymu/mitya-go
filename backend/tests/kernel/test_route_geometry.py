import httpx
import pytest

from planner.kernel import route_geometry
from tests.plugins.travel_roads.kernel import FakeOsrm


@pytest.mark.parametrize("failure", ["timeout", "http", "malformed", "invalid", "refused"])
def test_failed_shapes_pause_the_profile_then_retry_after_cooldown(tmp_path, monkeypatch, failure):
    now = [100.0]
    calls = []
    server = FakeOsrm()
    points = [(55.75, 37.60), (55.76, 37.62)]
    other = [(55.75, 37.60), (55.77, 37.64)]

    def failed(url, params, timeout):
        calls.append(url)
        if failure == "timeout":
            raise httpx.ReadTimeout("unavailable")
        payload = {
            "malformed": {"code": "Ok", "routes": []},
            "invalid": {"code": "Ok", "routes": [{"geometry": {"coordinates": [[999, 999], [999, 999]]}}]},
            "refused": {"code": "NoRoute"},
        }.get(failure, {})
        return httpx.Response(
            503 if failure == "http" else 200, json=payload, request=httpx.Request("GET", url)
        )

    monkeypatch.setattr(route_geometry.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(httpx, "get", failed)

    assert route_geometry.osrm_route_shape(points, "foot", tmp_path) is None
    assert route_geometry.osrm_route_shape(other, "foot", tmp_path) is None
    assert len(calls) == 1

    monkeypatch.setattr(httpx, "get", server)
    assert route_geometry.osrm_route_shape(points, "car", tmp_path) is not None
    assert route_geometry.osrm_route_shape(points, "foot", tmp_path) is None
    assert len(server.urls) == 1

    now[0] += route_geometry.COOLDOWN_S
    assert route_geometry.osrm_route_shape(points, "foot", tmp_path) is not None
    assert len(server.urls) == 2


def test_cached_shape_is_available_during_profile_cooldown(tmp_path, monkeypatch):
    server = FakeOsrm()
    points = [(55.75, 37.60), (55.76, 37.62)]
    other = [(55.75, 37.60), (55.77, 37.64)]
    monkeypatch.setattr(httpx, "get", server)
    cached = route_geometry.osrm_route_shape(points, "bike", tmp_path)
    assert cached is not None
    server.up = False

    assert route_geometry.osrm_route_shape(other, "bike", tmp_path) is None
    assert route_geometry.osrm_route_shape(points, "bike", tmp_path) == cached
    assert len(server.urls) == 2
