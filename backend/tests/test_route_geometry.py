import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from planner.kernel import route_geometry as shapes
from planner.kernel.records import Point

from tests.plugins.travel_roads.kernel import FakeOsrm, make_runtime, view_of

A = (55.7, 37.6)
B = (55.71, 37.61)
C = (55.72, 37.62)


def test_shipped_legs_precede_runtime_and_runtime_never_writes_shipped(tmp_path, monkeypatch):
    shipped = tmp_path / "shipped"
    runtime = tmp_path / "runtime"
    line = (A, (55.705, 37.604), B)
    shapes.store_shape_leg((A, B), "car", (A, C, B), runtime)
    path = shapes.shape_leg_path(shipped, (A, B), "car")
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(line))
    server = FakeOsrm()
    monkeypatch.setattr(httpx, "get", server)

    assert shapes.osrm_route_legs([A, B], "car", runtime, shipped_dir=shipped) == [line]
    assert server.urls == []
    before = path.read_text()
    assert shapes.osrm_route_legs([B, C], "car", runtime, shipped_dir=shipped)[0] is not None
    assert path.read_text() == before
    assert list(shipped.rglob("*.json")) == [path]
    assert shapes.shape_leg_path(runtime / "shapes", (B, C), "car").is_file()


def test_invalid_shipped_leg_falls_back_to_runtime(tmp_path, monkeypatch):
    shipped = tmp_path / "shipped"
    path = shapes.shape_leg_path(shipped, (A, B), "foot")
    path.parent.mkdir(parents=True)
    path.write_text("[]")
    line = (A, C, B)
    shapes.store_shape_leg((A, B), "foot", line, tmp_path)

    assert shapes.cached_shape_leg((A, B), "foot", tmp_path, shipped) == line


def test_cache_keys_round_endpoints_and_separate_direction_and_profile(tmp_path):
    nearby = (A[0] + 0.000001, A[1] - 0.000001)
    assert shapes.shape_leg_path(tmp_path, (A, B), "driving") == shapes.shape_leg_path(tmp_path, (nearby, B), "car")
    assert shapes.shape_leg_path(tmp_path, (A, B), "foot") != shapes.shape_leg_path(tmp_path, (A, B), "bike")
    assert shapes.shape_leg_path(tmp_path, (A, B), "foot") != shapes.shape_leg_path(tmp_path, (B, A), "foot")


@pytest.mark.parametrize("mode", ["car", "foot", "bike"])
def test_providers_split_true_osrm_legs_and_reuse_them_in_other_routes(tmp_path, monkeypatch, mode):
    first = (A, (55.706, 37.605), B)
    second = (B, (55.716, 37.615), C)
    calls = []

    def get(url, params, timeout):
        calls.append(url)
        assert params["steps"] == "true"
        route = {
            "geometry": {"coordinates": [[lon, lat] for lat, lon in (A, C, A, C)]},
            "legs": [{"steps": [{"geometry": {"coordinates": [[lon, lat] for lat, lon in piece]}}]} for piece in (first, second)],
        }
        return httpx.Response(200, json={"code": "Ok", "routes": [route]}, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", get)
    settings = {"travel-basic": {"external_shapes": True}}
    view = view_of(make_runtime(tmp_path, monkeypatch, settings))

    assert view.traced(mode, [Point(*point) for point in (A, B, C)]) == ((first, second), (False, False))
    assert view.traced(mode, [Point(*point) for point in (B, C)]) == ((second,), (False,))
    assert len(calls) == 1


def test_rate_limit_retries_honor_shared_backoff(monkeypatch):
    now = [100.0]
    sleeps = []
    calls = []

    def sleep(delay):
        sleeps.append(delay)
        now[0] += delay

    def get(url, params, timeout):
        calls.append(url)
        return httpx.Response(429 if len(calls) < 3 else 200, headers={"Retry-After": "2"})

    monkeypatch.setattr(shapes.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(shapes.time, "sleep", sleep)
    monkeypatch.setattr(httpx, "get", get)
    monkeypatch.setattr(shapes, "_server_retry_at", {})

    assert shapes.osrm_get("https://retry.test/route", {}, 2).status_code == 200
    assert sleeps == [2.0, 2.0]
    assert len(calls) == 3


def test_requests_share_one_concurrency_limit_per_server(monkeypatch):
    active = 0
    maximum = 0
    lock = threading.Lock()
    full = threading.Event()
    release = threading.Event()

    def get(url, params, timeout):
        nonlocal active, maximum
        with lock:
            active += 1
            maximum = max(maximum, active)
            if active == shapes.SERVER_WORKERS:
                full.set()
        release.wait(2)
        with lock:
            active -= 1
        return httpx.Response(200)

    monkeypatch.setattr(httpx, "get", get)
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(shapes.osrm_get, "https://concurrency.test/route", {}, 2) for _ in range(8)]
        try:
            assert full.wait(1)
            time.sleep(0.02)
            assert maximum == shapes.SERVER_WORKERS
        finally:
            release.set()
        assert all(future.result().status_code == 200 for future in futures)
