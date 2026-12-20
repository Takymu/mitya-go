import threading
import time
from dataclasses import dataclass, replace
from types import SimpleNamespace

import httpx
import pytest
from planner.core.models import Transport
from planner.core.travel import PROFILES, OsrmTravel, TravelModel
from planner.kernel.api import Arrival
from planner.kernel import route_geometry
from planner.kernel.messages import message
from planner.kernel.records import Point
from planner.kernel.runtime import commands
from planner.plugins.travel_roads import roads

from tests.kernel.runtime.test_end_to_end import DEPOT, module
from tests.plugins.travel_roads.kernel import (
    DISPATCHER,
    ORDERS,
    OSRM,
    FakeOsrm,
    compute,
    demo_points,
    grid_m,
    make_runtime,
    service_of,
    view_of,
)

ROADS = {"travel-roads": {"osrm_url": OSRM}}
POINTS = {order.id: order.point for order in ORDERS}


def roads_notes(plan):
    return tuple(note for note in plan.notes if note.key.startswith("travel-roads."))


@dataclass(frozen=True)
class NoParking:
    def expected(self, points, orders, view):
        return [Arrival() for _ in points]

    def sample(self, point, at, seed, view):
        return Arrival()


def rows(matrix):
    return tuple(tuple(int(value) for value in row) for row in matrix)


def test_without_osrm_the_demo_car_matrix_equals_the_first_stage_estimate(tmp_path, monkeypatch):
    places = demo_points()
    expected = TravelModel(places)

    matrix = view_of(make_runtime(tmp_path, monkeypatch)).travel("car", [Point(*place) for place in places])

    assert matrix.time_min == rows(expected.time_min(Transport.CAR))
    assert matrix.distance_m == rows(expected.distance_m())


def test_with_osrm_the_demo_car_matrix_equals_the_first_stage_road_model(tmp_path, monkeypatch):
    monkeypatch.setattr(httpx, "get", FakeOsrm())
    places = demo_points()
    expected = OsrmTravel(places, OSRM, cache_dir=tmp_path / "first-stage")
    runtime = make_runtime(tmp_path, monkeypatch, ROADS)

    matrix = view_of(runtime).travel("car", [Point(*place) for place in places])

    assert expected.connected
    assert matrix.time_min == rows(expected.time_min(Transport.CAR))
    assert matrix.distance_m == rows(expected.distance_m())


def test_when_osrm_is_down_the_plan_notes_the_straight_line_estimate_and_osrm_rests(tmp_path, monkeypatch):
    server = FakeOsrm(up=False)
    monkeypatch.setattr(httpx, "get", server)
    runtime = make_runtime(tmp_path, monkeypatch, ROADS)
    places = [order.point for order in ORDERS]

    notes = roads_notes(compute(runtime).plan)
    matrix = view_of(runtime).travel("car", places)

    assert notes == (message("travel-roads", "fallback"),)
    assert matrix.distance_m == rows(TravelModel([(point.lat, point.lon) for point in places]).distance_m())
    assert len(server.urls) == 1


@pytest.mark.parametrize(("status", "code", "rests"), [(400, "NoRoute", False), (503, "", True), (429, "", True)])
def test_a_refused_map_line_keeps_road_distances_and_only_a_failing_server_rests_osrm(
    tmp_path, monkeypatch, status, code, rests
):
    server = FakeOsrm(refusals={"route": (status, code)})
    monkeypatch.setattr(httpx, "get", server)
    runtime = make_runtime(tmp_path, monkeypatch, ROADS)
    places = [order.point for order in ORDERS]

    view_of(runtime).path("car", places[:2])
    notes = []
    matrix = view_of(runtime, notes.append).travel("car", places)

    assert [service_of(url) for url in server.urls] == (["route"] * (3 if status == 429 else 1) if rests else ["route", "table"])
    assert notes == ([message("travel-roads", "fallback")] if rests else [])
    assert (matrix.distance_m[0][1] == round(grid_m((37.60, 55.76), (37.60, 55.77)))) is not rests


def test_a_refusal_is_logged_without_the_server_credentials_or_the_points(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(httpx, "get", FakeOsrm(refusals={"table": (401, "")}))
    runtime = make_runtime(tmp_path, monkeypatch, {"travel-roads": {"osrm_url": "http://user:s3cret@osrm.test"}})

    view_of(runtime).travel("car", [order.point for order in ORDERS])

    assert "OSRM table" in caplog.text
    assert "s3cret" not in caplog.text and "55.76" not in caplog.text


class Flaky(FakeOsrm):
    def __call__(self, url, params=None, timeout=None):
        self.up = bool(self.urls)
        return super().__call__(url, params, timeout)


def test_a_plan_solved_on_straight_lines_is_validated_on_them_even_when_osrm_returns_mid_calculation(
    tmp_path, monkeypatch
):
    server = Flaky()
    monkeypatch.setattr(httpx, "get", server)
    monkeypatch.setattr(roads, "COOLDOWN_S", 0.0)
    runtime = make_runtime(tmp_path, monkeypatch, ROADS)

    outcome = compute(runtime)
    car = [DEPOT, *(POINTS[order_id] for order_id in outcome.plan.routes["e1"])]
    straight = rows(TravelModel([(point.lat, point.lon) for point in car]).distance_m())

    assert roads_notes(outcome.plan) == (message("travel-roads", "fallback"),) and len(server.urls) == 1
    assert outcome.evaluation.routes["e1"].distance_m == sum(straight[i][i + 1] for i in range(len(car) - 1))


class Hanging(FakeOsrm):
    def __init__(self):
        super().__init__()
        self.release = threading.Event()

    def __call__(self, url, params=None, timeout=None):
        self.release.wait(5)
        return super().__call__(url, params, timeout)


def test_a_cancelled_calculation_stops_waiting_for_a_hanging_osrm(tmp_path, monkeypatch):
    server = Hanging()
    monkeypatch.setattr(httpx, "get", server)
    cancel = threading.Event()
    view = replace(view_of(make_runtime(tmp_path, monkeypatch, ROADS)), cancel=cancel)
    threading.Timer(0.2, cancel.set).start()

    started = time.monotonic()
    matrix = view.travel("car", [order.point for order in ORDERS])
    waited = time.monotonic() - started
    server.release.set()

    assert waited < 2
    assert matrix.distance_m == rows(TravelModel([(order.point.lat, order.point.lon) for order in ORDERS]).distance_m())


def test_cancelled_requests_cannot_accumulate_background_workers(monkeypatch):
    server = Hanging()
    workers = []
    thread = threading.Thread

    def start_worker(**kwargs):
        worker = thread(**kwargs)
        workers.append(worker)
        return worker

    monkeypatch.setattr(httpx, "get", server)
    monkeypatch.setattr(roads, "threading", SimpleNamespace(Thread=start_worker))
    try:
        for _ in range(route_geometry.SERVER_WORKERS + 4):
            cancel = threading.Event()
            timer = threading.Timer(0.03, cancel.set)
            timer.start()
            assert roads.fetched("https://cancel-backlog.test/route", {}, 2, cancel) is None
            timer.join()
        assert len(workers) <= route_geometry.SERVER_WORKERS
    finally:
        server.release.set()
        for worker in workers:
            worker.join(2)


def test_cancellation_while_waiting_for_a_server_slot_sends_no_obsolete_request(monkeypatch):
    slots = threading.BoundedSemaphore(1)
    slots.acquire()
    monkeypatch.setitem(route_geometry._server_slots, "cancel-slot.test", slots)
    calls = []
    monkeypatch.setattr(httpx, "get", lambda *args, **kwargs: calls.append(args) or httpx.Response(200))
    cancel = threading.Event()
    timer = threading.Timer(0.03, cancel.set)
    timer.start()
    try:
        assert roads.fetched("https://cancel-slot.test/route", {}, 2, cancel) is None
    finally:
        timer.join()
        slots.release()
    time.sleep(0.15)
    assert calls == []


def test_a_single_point_needs_no_table_and_leaves_no_note(tmp_path, monkeypatch):
    server = FakeOsrm()
    monkeypatch.setattr(httpx, "get", server)

    notes = []
    matrix = view_of(make_runtime(tmp_path, monkeypatch, ROADS), notes.append).travel("car", [ORDERS[0].point])

    assert matrix.distance_m == ((0,),) and notes == [] and server.urls == []


def test_a_table_larger_than_osrm_accepts_is_estimated_without_asking(tmp_path, monkeypatch):
    server = FakeOsrm()
    monkeypatch.setattr(httpx, "get", server)
    runtime = make_runtime(tmp_path, monkeypatch, ROADS)
    places = [Point(55.0 + index / 1000, 37.0) for index in range(101)]

    notes = []
    matrix = view_of(runtime, notes.append).travel("car", places)

    assert notes == [message("travel-roads", "too-many-points", points=101, limit=100)]
    assert matrix.distance_m == rows(TravelModel([(point.lat, point.lon) for point in places]).distance_m())
    assert server.urls == []


def test_road_distances_are_reused_from_the_cache_when_osrm_goes_down(tmp_path, monkeypatch):
    server = FakeOsrm()
    monkeypatch.setattr(httpx, "get", server)
    runtime = make_runtime(tmp_path, monkeypatch, ROADS)
    places = [order.point for order in ORDERS]
    first = view_of(runtime).travel("car", places)

    server.up = False
    notes = []
    again = view_of(runtime, notes.append).travel("car", places)

    assert again == first and notes == [] and len(server.urls) == 1
    assert first.distance_m[0][1] == round(grid_m((37.60, 55.76), (37.60, 55.77)))


def test_with_a_parking_model_the_car_matrix_drops_its_own_parking_allowance(tmp_path, monkeypatch):
    parking = module(
        "toy-parking",
        lambda api: api.add("arrival", NoParking(), key="car"),
        provides=("arrival:car",),
        requires=("travel-time:car",),
    )
    places = [order.point for order in ORDERS]
    model = TravelModel([(point.lat, point.lon) for point in places])
    without = make_runtime(tmp_path / "without", monkeypatch)
    with_parking = make_runtime(tmp_path / "with", monkeypatch, extra=(parking,))

    plain = view_of(without).travel("car", places).time_min
    parked = view_of(with_parking).travel("car", places).time_min

    assert plain[0][1] == round(PROFILES[Transport.CAR].minutes(model.distance_km(0, 1)))
    assert parked[0][1] == round(PROFILES[Transport.CAR].minutes(model.distance_km(0, 1)) - 5)


def rounded(lines):
    return [[(round(lat, 6), round(lon, 6)) for lat, lon in line] for line in lines]


def test_a_route_is_drawn_along_the_roads_leg_by_leg_in_latitude_longitude_order(tmp_path, monkeypatch):
    server = FakeOsrm()
    monkeypatch.setattr(httpx, "get", server)
    route = [Point(55.75, 37.60), ORDERS[0].point, ORDERS[1].point]

    lines = view_of(make_runtime(tmp_path, monkeypatch, ROADS)).path("car", route)

    assert rounded(lines) == [
        [(55.75, 37.6), (55.755, 37.6), (55.76, 37.6)],
        [(55.76, 37.6), (55.765, 37.6), (55.77, 37.6)],
    ]
    assert server.urls[0].startswith(f"{OSRM}/route/v1/driving/")


def test_without_a_configured_server_the_map_lines_come_from_the_public_osrm(tmp_path, monkeypatch):
    server = FakeOsrm()
    monkeypatch.setattr(httpx, "get", server)

    view_of(make_runtime(tmp_path, monkeypatch)).path("car", [ORDERS[0].point, ORDERS[1].point])

    assert server.urls[0].startswith("https://router.project-osrm.org/route/v1/driving/")


def test_when_osrm_is_down_the_route_is_drawn_with_straight_legs(tmp_path, monkeypatch):
    monkeypatch.setattr(httpx, "get", FakeOsrm(up=False))
    route = [order.point for order in ORDERS[:3]]

    lines = view_of(make_runtime(tmp_path, monkeypatch, ROADS)).path("car", route)

    assert rounded(lines) == [[(55.76, 37.6), (55.77, 37.6)], [(55.77, 37.6), (55.78, 37.6)]]


class Broken(FakeOsrm):
    @staticmethod
    def table(places):
        return {"distances": [[-5.0] * len(places) for _ in places]}

    @staticmethod
    def route(places):
        return {"routes": [{"geometry": {"coordinates": [[None, None], *map(list, places)]}}]}


def test_a_malformed_osrm_reply_is_neither_used_nor_cached(tmp_path, monkeypatch):
    monkeypatch.setattr(httpx, "get", Broken())
    runtime = make_runtime(tmp_path, monkeypatch, ROADS)
    places = [order.point for order in ORDERS]
    straight = rows(TravelModel([(point.lat, point.lon) for point in places]).distance_m())

    broken = (view_of(runtime).travel("car", places), view_of(runtime).path("car", places[:3]))
    monkeypatch.setattr(httpx, "get", FakeOsrm())
    healed = (view_of(runtime).travel("car", places), view_of(runtime).path("car", places[:3]))

    assert broken[0].distance_m == straight
    assert rounded(broken[1]) == [[(55.76, 37.6), (55.77, 37.6)], [(55.77, 37.6), (55.78, 37.6)]]
    assert healed[0].distance_m[0][1] == round(grid_m((37.60, 55.76), (37.60, 55.77)))
    assert rounded(healed[1]) == [
        [(55.76, 37.6), (55.765, 37.6), (55.77, 37.6)],
        [(55.77, 37.6), (55.775, 37.6), (55.78, 37.6)],
    ]


def test_distances_and_map_lines_keep_server_identity(tmp_path, monkeypatch):
    server = FakeOsrm()
    monkeypatch.setattr(httpx, "get", server)
    places = [order.point for order in ORDERS]

    for name in ("a", "b", "a"):
        settings = {"travel-roads": {"osrm_url": f"http://{name}.osrm.test"}}
        runtime = make_runtime(tmp_path / name, monkeypatch, settings, cache_dir=tmp_path / "cache")
        try:
            view_of(runtime).travel("car", places)
            view_of(runtime).path("car", places[:2])
        finally:
            runtime.store.close()

    assert [url.split("/")[2] for url in server.urls] == ["a.osrm.test"] * 2 + ["b.osrm.test"] * 2


def test_custom_osrm_ignores_unscoped_supplied_car_geometry(tmp_path, monkeypatch):
    server = FakeOsrm()
    monkeypatch.setattr(httpx, "get", server)
    points = [order.point for order in ORDERS[:2]]
    pair = tuple((point.lat, point.lon) for point in points)
    shipped = tmp_path / "data" / "cache" / "shapes"
    path = route_geometry.shape_leg_path(shipped, pair, "car")
    path.parent.mkdir(parents=True)
    path.write_text("[[55.76,37.6],[55.765,37.8],[55.77,37.6]]")
    runtime = make_runtime(tmp_path, monkeypatch, ROADS)

    lines = view_of(runtime).path("car", points)

    assert len(server.urls) == 1
    assert rounded(lines) == [[(55.76, 37.6), (55.765, 37.6), (55.77, 37.6)]]


def test_a_route_longer_than_osrm_accepts_is_still_drawn_along_the_roads(tmp_path, monkeypatch):
    server = FakeOsrm()
    monkeypatch.setattr(httpx, "get", server)
    route = [Point(55.75 + index / 1000, 37.60) for index in range(30)]

    lines = view_of(make_runtime(tmp_path, monkeypatch, ROADS)).path("car", route)

    assert [len(line) for line in lines] == [3] * 29
    assert max(url.count(";") + 1 for url in server.urls) <= 25


def test_after_a_stop_moves_only_its_legs_are_asked_again(tmp_path, monkeypatch):
    server = FakeOsrm()
    monkeypatch.setattr(httpx, "get", server)
    runtime = make_runtime(tmp_path, monkeypatch, ROADS)
    route = [Point(55.75 + index / 100, 37.60) for index in range(10)]
    moved = [*route[:4], Point(55.795, 37.61), *route[5:]]

    view_of(runtime).path("car", route)
    lines = view_of(runtime).path("car", moved)

    assert len(server.urls) == 2 and server.urls[1].count(";") + 1 == 3
    assert [len(line) for line in lines] == [3] * 9


def test_the_road_cache_keeps_only_the_newest_answers(tmp_path, monkeypatch):
    server = FakeOsrm()
    monkeypatch.setattr(httpx, "get", server)
    monkeypatch.setattr(roads, "CACHE_FILES", 1)
    runtime = make_runtime(tmp_path, monkeypatch, ROADS)
    older, newer = [order.point for order in ORDERS[:5]], [order.point for order in ORDERS]

    for places in (older, newer):
        view_of(runtime).travel("car", places)
    server.up = False
    notes = []
    for places in (older, newer):
        view_of(runtime, notes.append).travel("car", places)

    assert notes == [message("travel-roads", "fallback")] and len(server.urls) == 3


def test_the_reference_describes_the_car_speeds_and_the_detour_factor(tmp_path, monkeypatch):
    text = commands.ask(make_runtime(tmp_path, monkeypatch), "travel-roads.describe", {}, DISPATCHER)

    assert text.startswith("Машина: надбавка 5 мин")
    assert "0-3: 18, 3-10: 28, 10-30: 45, 30+: 65" in text
    assert "0.5: 1.74, 2: 1.61, 6: 1.48, 20: 1.25, 60: 1.19" in text
