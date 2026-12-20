"""Regression tests for the map used by the dispatcher, independent of external routers."""
from itertools import pairwise

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from planner.dispatch import api, roads
from planner.dispatch.planning import Planner
from planner.dispatch.service import Store, command, demo, view
from planner.kernel.route_geometry import haversine_km


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    for name in ("OSRM_URL", "MITYA_OSRM_CAR_URL", "MITYA_OSRM_BIKE_URL", "MITYA_OSRM_FOOT_URL"):
        monkeypatch.delenv(name, raising=False)


def coordinates(person):
    return person.lat, person.lon


@pytest.mark.parametrize("mode", ["car", "foot", "bike"])
def test_all_demo_directions_are_road_geometry(mode):
    cache = roads.bundled(mode)
    assert len(cache) == 19 * 18
    for (a, b), (metres, line) in cache.items():
        assert (b, a) in cache
        assert len(line) > 2
        assert haversine_km(a, line[0]) < .1 and haversine_km(b, line[-1]) < .1
        length = sum(haversine_km(p, q) * 1000 for p, q in pairwise(line))
        assert length == pytest.approx(metres, rel=.01, abs=5)


def test_modes_and_direction_change_the_path_and_travel_times():
    shift = demo()
    pair = coordinates(shift.workers["m1"]), coordinates(shift.jobs["1042"])
    tables = [roads.table(mode, pair, "") for mode in ("car", "bike", "foot")]
    assert len({table.leg(0, 1)["points"] for table in tables}) == 3
    assert len({table.leg(0, 1)["minutes"] for table in tables}) == 3
    assert tables[0].leg(0, 1)["metres"] != tables[0].leg(1, 0)["metres"]


@pytest.mark.parametrize("offset,source", [(0, "osrm"), (.0001, "local")])
def test_both_cached_and_new_addresses_cross_the_ob_on_a_bridge(offset, source):
    day = demo()
    a, b = coordinates(day.workers["m1"]), coordinates(day.jobs["1051"])
    leg = roads.table("car", (a, (b[0]+offset, b[1]+offset)), "").leg(0, 1)
    assert leg["source"] == source
    # Bridge endpoints of OSM way 245939299, Димитровский мост.
    assert ((55.023500, 82.896567), (55.018831, 82.889164)) in list(pairwise(leg["points"]))
    assert leg["metres"] > 8000


def test_outside_network_no_false_straight_line():
    leg = roads.table("foot", ((55.03, 82.91), (55.4, 83.3)), "").leg(0, 1)
    assert leg["source"] == "estimate" and leg["points"] is None
    assert leg["minutes"] > 0


def test_actual_and_proposed_routes_are_consistent():
    day = demo()
    p = Planner(day)
    for wid in day.workers:
        actual = [j.id for j in day.jobs.values() if j.actual == wid]
        assert not p.check(wid, actual)[1]
    result = view(day)
    for wid, legs in result["geometry"].items():
        assert [leg["job"] for leg in legs] == result["routes"][wid]
        for leg in legs:
            assert leg["source"] == "osrm" and len(leg["points"]) > 2
            assert leg["minutes"] == next(j["minutes"] for j in result["jobs"] if j["id"] == leg["job"])


def test_map_preview_is_read_only_and_matches_a_later_commit(tmp_path, monkeypatch):
    store = Store(tmp_path / "day.sqlite3")
    monkeypatch.setattr(api, "store", store)
    app = FastAPI()
    app.include_router(api.router)
    with TestClient(app) as client:
        before = client.get("/api/dispatch").json()
        query = "/api/dispatch/preview?revision=0&job=1042&worker=m6"
        preview = client.get(query).json()
        assert preview["geometry"]["m1"] != before["geometry"]["m1"]
        assert preview["geometry"]["m6"] != before["geometry"]["m6"]
        assert client.get("/api/dispatch").json() == before
        saved = client.post("/api/dispatch", json=dict(revision=0, action="assign", key="1042",
                                                        worker="m6", reason="Есть ключи")).json()
        assert preview["geometry"] == saved["geometry"]
        assert client.get(query).status_code == 409
        tiles = client.get("/api/dispatch/streets/11965/5179.svg")
        assert tiles.status_code == 200 and "<path" in tiles.text


def test_offline_after_absence_and_urgent_call():
    day = demo()
    command(day, "confirm")
    command(day, "absence", worker="m1")
    command(day, "new", data=dict(id="new", title="Авария", skill="Сантехника", permit="Вода",
            address="Сибирская, 40", lat=55.03584, lon=82.908392, start="09:00", end="10:15", duration=30, urgent=True))
    result = view(day)
    assert not result["geometry"]["m1"]
    assert all(leg["source"] == "osrm" for ls in result["geometry"].values() for leg in ls)
    assert any(leg["job"] == "new" for ls in result["geometry"].values() for leg in ls)


def test_out_of_order_completion_uses_actual_predecessors_after_reload(tmp_path):
    store = Store(tmp_path / "orders.sqlite")
    day = store.apply(lambda d: command(d, "confirm"))
    assert day.routes["m3"] == ["1043", "1050", "1052"]
    expected = []
    for jid in ("1052", "1050", "1043"):
        expected.append(jid)
        for action in ("accept", "done"):
            store.apply(lambda d: command(d, action, jid, "m3"))
        day = store.apply()
        result = view(day)
        legs = result["geometry"]["m3"]
        assert day.routes["m3"][:len(expected)] == expected
        assert [leg["job"] for leg in legs] == day.routes["m3"]
        assert result["report"]["travel"] == sum(
            leg["minutes"] for route in result["geometry"].values() for leg in route
        )
        for leg in legs[:len(expected)]:
            job = day.jobs[leg["job"]]
            assert (job.travel_min, job.travel_m) == (leg["minutes"], leg["metres"])
    assert len({day.jobs[jid].finished for jid in expected}) == 1


@pytest.mark.parametrize("first", ["demo", "worker", "home", "plan"])
def test_time_starts_with_first_calculation_even_without_explicit_plan(monkeypatch, first):
    import time
    from planner.dispatch.models import Day

    monkeypatch.setattr(time, "time", lambda: 10_000.)
    day = demo()
    if first != "demo":
        day = Day(day=day.day, demo=True, workers=day.workers, jobs=day.jobs)
        assert day.started is None
        command(day, first, data=day.workers["m1"].model_dump())
    assert day.started == 10_000
    monkeypatch.setattr(time, "time", lambda: 10_080.)
    command(day, "plan")
    monkeypatch.setattr(time, "time", lambda: 10_091.)
    command(day, "confirm")
    assert view(day)["report"]["elapsed"] == 91


@pytest.mark.slow
def test_peak_city_shift_and_extra_call():
    """Distinct street locations, all three modes. Includes cold matrix computation."""
    import random
    import time

    day = demo()
    vertices = roads.network("car").points
    rng = random.Random(1894)
    places = iter(rng.sample(range(len(vertices)), 400))

    def moved(record, i):
        lat, lon = vertices[next(places)]
        return record.model_copy(update={"id": str(i), "lat": float(lat), "lon": float(lon)})

    day.workers = {str(i): moved(person, i) for i, person in enumerate(list(day.workers.values()) * 17) if i < 100}
    day.jobs = {str(i): moved(job, i) for i, job in enumerate(list(day.jobs.values()) * 25)}
    day.routes, day.proposals = {}, {}
    start = time.perf_counter()
    planner = Planner(day)
    planner.rebuild()
    assert not planner.evaluate().violations
    print("300 street locations × 100 workers", time.perf_counter() - start, "s,", len(day.proposals), "proposed")
    assert len(day.proposals) > 250
    assert time.perf_counter() - start < 60
    # Free one slot, then check that early jobs do not trigger a new full table.
    day.jobs.pop("299")
    Planner(day).rebuild()
    start = time.perf_counter()
    command(day, "new", data=dict(id="new", title="Авария", skill="Сантехника", permit="Вода",
            address="Сибирская, 40", lat=55.03584, lon=82.908392, start="09:00", end="10:15", duration=30, urgent=True))
    assert "new" in day.proposals and not Planner(day).evaluate().violations
    print("urgent", time.perf_counter() - start, "s")
    assert time.perf_counter() - start < 5
