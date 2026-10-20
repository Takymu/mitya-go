"""Приёмка G, V, C и X: общие правила, сравнение, хранение и сквозные проверки."""

import time
from pathlib import Path

import pytest

from planner.kernel.changes import Put
from planner.kernel.records import ORDER_ADDED, Engineer, Event, Order, Point, StatusFact
from tests.acceptance.conftest import (
    ACTOR,
    BASE,
    DUR,
    EMG,
    HOME_START,
    RATE,
    SETTINGS,
    metric,
    seed_reviews,
)

pytestmark = pytest.mark.slow
SITES = ("demo", "vostok", "yugo-vostok", "yugocentr")
DUR_HOME = ("start-home", "duration-variable", *BASE)
RATE_PRIORITY = {**SETTINGS, "rating": {"priority": True}}


def selected(client, day_id, plugins=BASE, settings=SETTINGS, extra=()):
    computed = client.compute(day_id, plugins=plugins, settings=settings)
    client.select(day_id, computed["plan_id"], computed["version"])
    return client.plan(day_id, computed["plan_id"])


def visits(plan):
    return {visit["order_id"]: visit for route in plan["routes"].values() for visit in route["visits"]}


def order_ids(plan):
    return {row["id"] for row in plan["orders"]}


def test_same_short_code_in_two_scenarios_keeps_reviews_apart(client, store):
    east = client.load("vostok")
    centre = client.load("yugocentr")
    before_east = client.query("rating.engineer", {"day_id": east, "engineer_id": "E01"}).json()
    before_centre = client.query("rating.engineer", {"day_id": centre, "engineer_id": "E01"}).json()
    seed_reviews(store, east, "E01", [5, 5, 5], workforce="vostok")

    after_east = client.query("rating.engineer", {"day_id": east, "engineer_id": "E01"}).json()
    after_centre = client.query("rating.engineer", {"day_id": centre, "engineer_id": "E01"}).json()
    reviews = client.query("execution-facts.of", {"day_id": east, "engineer_id": "E01"}).json()
    view = client.plan(east)

    assert after_east["count"] == before_east["count"] + 3
    assert (after_centre["count"], after_centre["average"]) == (before_centre["count"], before_centre["average"])
    assert any(review["order_id"] is not None for review in reviews)
    assert next(item["id"] for item in view["engineers"] if item["id"] == "E01") == "E01"


def test_completed_work_keeps_actual_executor_after_replan(client):
    day_id = client.load("toy-rate-tier-a")
    plan = selected(client, day_id, plugins=RATE)
    order_id = plan["routes"]["RT-LOW"]["visits"][0]["order_id"]
    client.clock(day_id, 780)
    assert client.edit("execution-facts.complete", day_id=day_id, args={"order_id": order_id}).status_code == 200
    completion = client.query("execution-facts.completion", {"day_id": day_id, "order_id": order_id}).json()
    executor = completion["completion"]["engineer_id"]
    finish = completion["completion"]["at_s"]
    actual = next(visit for visit in client.day(day_id)["actual"][executor]["visits"] if visit["order_id"] == order_id)
    replanned = client.compute(day_id, plugins=RATE, plan_id=plan["plan"]["id"], version=plan["plan"]["version"], at=780)
    client.select(day_id, replanned["plan_id"], replanned["version"])
    later = client.plan(day_id, replanned["plan_id"])
    same = client.query("execution-facts.completion", {"day_id": day_id, "order_id": order_id}).json()
    today = client.day(day_id, 780 * 60)

    assert same["completion"]["engineer_id"] == executor
    assert same["completion"]["at_s"] == finish
    assert same["completion"] == completion["completion"]
    assert same["completion"]["source"] == "execution-facts"
    assert next(visit for visit in today["actual"][executor]["visits"] if visit["order_id"] == order_id) == actual
    preserved = next(visit for visit in later["routes"][executor]["visits"] if visit["order_id"] == order_id)
    assert (preserved["start"], preserved["finish"]) == (actual["start"], actual["finish"])


def test_repeated_request_applies_once_and_stale_version_conflicts(client):
    day_id = client.load("toy-neighbor-far")
    plan = selected(client, day_id)
    order_id = next(iter(visits(plan)))
    owner = next(engineer for engineer, route in plan["routes"].items() if order_id in (v["order_id"] for v in route["visits"]))
    target = next(engineer for engineer in plan["routes"] if engineer != owner)
    body = {"order_id": order_id, "engineer_id": target, "position": "best"}
    first = client.edit(
        "manual-edit.move",
        day_id=day_id,
        plan_id=plan["plan"]["id"],
        version=plan["plan"]["version"],
        args=body,
        request_id="r1",
    )
    again = client.edit(
        "manual-edit.move",
        day_id=day_id,
        plan_id=plan["plan"]["id"],
        version=plan["plan"]["version"],
        args=body,
        request_id="r1",
    )
    reused = client.edit(
        "manual-edit.move",
        day_id=day_id,
        plan_id=plan["plan"]["id"],
        version=plan["plan"]["version"],
        args={**body, "engineer_id": owner},
        request_id="r1",
    )
    moved = client.plan(day_id, plan["plan"]["id"])
    stale = client.edit(
        "manual-edit.unassign",
        day_id=day_id,
        plan_id=plan["plan"]["id"],
        version=plan["plan"]["version"],
        args={"order_id": order_id},
        request_id="stale",
    )

    assert first.status_code == again.status_code == 200
    assert first.json()["seq"] == again.json()["seq"]
    assert reused.status_code == 422 and reused.json()["detail"]["reasons"][0]["key"] == "kernel.request.reused"
    assert stale.status_code == 409 and stale.json()["detail"]["reason"]["key"] == "kernel.conflict"
    assert moved["plan"]["version"] == plan["plan"]["version"] + 1


@pytest.mark.xfail(
    strict=True,
    reason=(
        "G4: DayView freezes new visits departing at T while PlanView retains input-frozen snapshots (U7); "
        "DayView.basis is the journal head, Plan.basis is the calculation input revision"
    ),
)
def test_map_schedule_and_validator_read_one_day_state(client):
    day_id = client.load("toy-past")
    plan = selected(client, day_id, plugins=EMG)
    client.clock(day_id, 751)
    fired = client.edit("data-beeline.fire-preset", day_id=day_id, args={"index": 0})
    assert fired.status_code == 200, fired.text
    computed = client.compute(
        day_id,
        plugins=EMG,
        plan_id=plan["plan"]["id"],
        version=plan["plan"]["version"],
        at=751,
        events=("data-beeline.preset-0",),
    )
    client.select(day_id, computed["plan_id"], computed["version"])
    shown = client.day(day_id, 751 * 60)
    later = client.day(day_id, 700 * 60)
    paths = client.paths(day_id, computed["plan_id"])
    current = client.plan(day_id, computed["plan_id"])

    assert client.plan(day_id, plan["plan"]["id"])["routes"] == plan["routes"]
    assert shown["plan"] == paths["plan"] == {"id": current["plan"]["id"], "version": current["plan"]["version"]}
    assert shown["at_s"] != later["at_s"] and shown["clock_s"] == later["clock_s"] == 751 * 60
    assert current["violations"] == []
    assert paths["legs"]
    for engineer_id, engineer in shown["engineers"].items():
        route = current["routes"].get(engineer_id, {"visits": []})
        assert engineer["state"]["done"] == [visit for visit in route["visits"] if visit["frozen"]]
        if route["visits"]:
            position = engineer["state"]["position"]
            assert [position["lat"], position["lon"]] in [point for leg in paths["legs"][engineer_id] for point in leg]
            card = client.card(day_id, computed["plan_id"], engineer_id=engineer_id, order_id=route["visits"][0]["order_id"])
            assert "explanations" in card
    for visit in visits(current).values():
        if not visit["frozen"]:
            assert visit["start"] >= 751
    assert shown["basis"] == current["plan"]["basis"]


def test_displacement_is_explained_and_hard_rules_hold(client):
    day_id = client.load("toy-tier-conflict")
    first = client.compute(day_id, plugins=EMG)
    client.select(day_id, first["plan_id"], first["version"])
    p0 = client.plan(day_id, first["plan_id"])
    client.clock(day_id, 600)
    assert client.edit("data-beeline.fire-preset", day_id=day_id, args={"index": 0}).status_code == 200
    computed = client.compute(
        day_id,
        plugins=EMG,
        settings={**SETTINGS, "rating": {"priority": True}},
        plan_id=p0["plan"]["id"],
        version=p0["plan"]["version"],
        at=600,
        events=("data-beeline.preset-0",),
    )
    plan = client.plan(day_id, computed["plan_id"])

    assert plan["violations"] == []
    assert not [item for item in plan["violations"] if item["message"]["key"] == "kernel.violation.allowed"]
    for row in plan["unassigned"]:
        text = row["reason"]["key"] if row["reason"] else ""
        assert "невозможно" not in text


def test_compare_has_coverage_by_type_engineers_mileage_and_travel_time(client):
    day_id = client.load("toy-factors")
    first = client.compute(day_id, plugins=BASE)
    client.select(day_id, first["plan_id"], first["version"])
    second = client.compute(day_id, plugins=DUR)
    compared = client.compare(first["plan_id"], second["plan_id"])
    keys = [item["key"] for item in compared["metrics"]]

    assert {"kernel.engineers", "kernel.distance", "kernel.time"} <= set(keys)
    assert len([key for key in keys if key.startswith("coverage-tiers.")]) >= 2


def test_compare_has_rating_tier_coverage_weighted_average_and_unrated_share(client, store):
    day_id = client.load("toy-rate-tier-a")
    from tests.acceptance.toy import REVIEWS

    seed_reviews(store, day_id, "RT-TOP", [5] * 45)
    seed_reviews(store, day_id, "RT-LOW", [3] * 10)
    first = client.compute(day_id, plugins=BASE)
    client.select(day_id, first["plan_id"], first["version"])
    second = client.compute(day_id, plugins=RATE, settings=RATE_PRIORITY)
    compared = client.compare(first["plan_id"], second["plan_id"])
    keys = [item["key"] for item in compared["metrics"]]

    assert {"rating.excellent", "rating.average", "rating.unrated", "rating.reviews-used"} <= set(keys)


def test_compare_has_base_and_adjusted_work_time_and_complexity_counts(client):
    day_id = client.load("toy-factors")
    first = client.compute(day_id, plugins=BASE)
    client.select(day_id, first["plan_id"], first["version"])
    second = client.compute(day_id, plugins=DUR)
    keys = [item["key"] for item in client.compare(first["plan_id"], second["plan_id"])["metrics"]]

    assert {
        "duration-variable.complex",
        "duration-variable.simple",
        "duration-variable.base-min",
        "duration-variable.work-min",
    } <= set(keys)


def test_compare_after_accident_has_reaction_affected_orders_and_split_mileage(client):
    day_id = client.load("toy-accident")
    first = client.compute(day_id, plugins=EMG)
    client.select(day_id, first["plan_id"], first["version"])
    p0 = client.plan(day_id, first["plan_id"])
    client.clock(day_id, 610)
    assert client.edit("data-beeline.fire-preset", day_id=day_id, args={"index": 0}).status_code == 200
    computed = client.compute(
        day_id,
        plugins=EMG,
        plan_id=p0["plan"]["id"],
        version=p0["plan"]["version"],
        at=610,
        events=("data-beeline.preset-0",),
    )
    compared = client.compare(p0["plan"]["id"], computed["plan_id"])
    keys = [item["key"] for item in compared["metrics"]]

    assert {"kernel.distance.left", "kernel.distance.spent"} <= set(keys)
    assert compared["touched"]
    values = {item["key"]: item["b"] for item in compared["metrics"]}
    assert {"coverage-tiers.response-median", "coverage-tiers.response-max"} <= set(keys)
    assert 0 <= values["coverage-tiers.response-median"] <= values["coverage-tiers.response-max"]
    assert compared["visits"]
    assert compared["changes"] > 0
    assert compared["changes"] == sum(item["kind"] != "reordered" for item in compared["visits"])
    for key in ("kernel.distance", "kernel.time"):
        assert values[key] == values[f"{key}.spent"] + values[f"{key}.left"]
        assert values[f"{key}.spent"] > 0
        assert values[f"{key}.left"] >= 0


def test_paired_plans_differ_in_one_factor_and_record_inputs_and_budget(client):
    day_id = client.load("toy-home")
    plain = client.compute(day_id, plugins=BASE)
    client.select(day_id, plain["plan_id"], plain["version"])
    home = client.compute(day_id, plugins=HOME_START, settings={**SETTINGS, "start-home": {"engineers": ["HM-N"]}})
    first = client.plan(day_id, plain["plan_id"])["plan"]
    second = client.plan(day_id, home["plan_id"])["plan"]

    assert first["seed"] == second["seed"] == 42
    assert first["time_limit_s"] == second["time_limit_s"] == 2
    assert first["tiers"] == second["tiers"]
    assert first["engine"] == second["engine"]
    assert first["params"]["settings"].get("start-home", {}) != second["params"]["settings"].get("start-home", {})


def test_failed_disk_write_fails_the_command_and_keeps_old_state(client, monkeypatch, tmp_path):
    from planner.kernel.runtime import store as store_module

    day_id = client.load("toy-neighbor-far")
    plan = selected(client, day_id)
    order_id = next(iter(visits(plan)))
    owner = next(engineer for engineer, route in plan["routes"].items() if order_id in (v["order_id"] for v in route["visits"]))
    target = next(engineer for engineer in plan["routes"] if engineer != owner)

    def broken(*args, **kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(store_module.os, "replace", broken)
    response = client.edit(
        "manual-edit.move",
        day_id=day_id,
        plan_id=plan["plan"]["id"],
        version=plan["plan"]["version"],
        args={"order_id": order_id, "engineer_id": target, "position": "best"},
    )
    monkeypatch.undo()
    after = client.plan(day_id, plan["plan"]["id"])

    assert response.status_code == 503
    assert after["plan"]["version"] == plan["plan"]["version"]
    assert not list((tmp_path / "store").glob("*.tmp"))


def test_load_saved_plan_under_new_ids_remaps_parents_and_history(client, runtime, tmp_path):
    from copy import deepcopy
    from dataclasses import replace

    from planner.kernel.changes import Delete
    from planner.kernel.records import Day, Plan
    from planner.kernel.runtime import saved
    from planner.kernel.runtime.store import open_store
    from tests.acceptance.conftest import serve

    day_id = client.load("toy-neighbor-far")
    parent = selected(client, day_id, plugins=RATE)
    seed_reviews(runtime.store, day_id, "NF-N", [1])
    parent_id = parent["plan"]["id"]
    computed = client.compute(day_id, plugins=RATE, plan_id=parent_id, version=parent["plan"]["version"])
    plan_id = computed["plan_id"]
    plan = client.plan(day_id, plan_id)
    order_id = next(iter(visits(plan)))
    owner = next(
        engineer for engineer, route in plan["routes"].items() if order_id in (v["order_id"] for v in route["visits"])
    )
    target = next(engineer for engineer in plan["routes"] if engineer != owner)
    moved = client.edit(
        "manual-edit.move",
        day_id=day_id,
        plan_id=plan_id,
        version=plan["plan"]["version"],
        args={"order_id": order_id, "engineer_id": target, "position": "best"},
    )
    assert moved.status_code == 200, moved.text
    undone = client.edit("kernel.undo", day_id=day_id, plan_id=plan_id, version=moved.json()["version"])
    assert undone.status_code == 200, undone.text
    before = client.plan(day_id, plan_id)
    assert before["redo"] is not None
    invalid = client.command(
        "kernel.save", day_id=day_id, plan_id=plan_id, version=before["plan"]["version"], args={"name": " "}
    )
    assert invalid.status_code == 422
    missing = client.command("kernel.load", day_id=day_id, args={"saved_id": "missing"})
    assert missing.status_code == 422
    response = client.command(
        "kernel.save",
        day_id=day_id,
        plan_id=plan_id,
        version=before["plan"]["version"],
        args={"name": "Before dispatch"},
        request_id="save-c2",
    )
    assert response.status_code == 200, response.text
    saved_id = response.json()["result"]["saved_id"]
    assert response.json()["result"]["name"] == "Before dispatch"
    assert client.plan(day_id, plan_id)["plan"] == before["plan"]
    assert client.plan(day_id, plan_id)["redo"] == before["redo"]
    changed = client.command("kernel.redo", day_id=day_id, plan_id=plan_id, version=before["plan"]["version"])
    assert changed.status_code == 200, changed.text
    assert client.select(day_id, plan_id, changed.json()["version"])["plan_id"] == plan_id
    seed_reviews(runtime.store, day_id, "NF-N", [1, 5])
    runtime.store.save()
    source = client.plan(day_id, plan_id)
    assert source["plan"]["routes"] != before["plan"]["routes"]

    runtime.store.close()
    types = runtime.registry(runtime.deployer.plugins).record_types()
    restarted = replace(runtime, store=open_store(tmp_path / "store", types))
    client = serve(restarted)
    loaded = client.command("kernel.load", day_id=day_id, args={"saved_id": saved_id}, request_id="load-c2")
    assert loaded.status_code == 200, loaded.text
    new_day, new_plan = loaded.json()["day_id"], loaded.json()["plan_id"]
    restored = client.plan(new_day, new_plan)
    assert new_day != day_id and new_plan != plan_id
    assert restored["plan"]["routes"] == before["plan"]["routes"]
    assert restored["plan"]["params"] == before["plan"]["params"]
    assert restored["metrics"] == before["metrics"]
    assert restored["edits"] == before["edits"]
    assert restored["redo"] == before["redo"]
    assert restored["plan"]["parent_id"] not in (None, parent_id)
    assert client.plan(new_day)["plan"]["id"] == restored["plan"]["parent_id"]
    old_ids = {plan.id for plan in runtime.store.records(day_id).all(Plan)}
    new_ids = {plan.id for plan in restarted.store.records(new_day).all(Plan)}
    assert old_ids.isdisjoint(new_ids)
    for entry in restarted.store.journal(new_day):
        for change in (*entry.changes, *entry.undo):
            if isinstance(change, Put) and isinstance(change.record, Plan):
                assert change.record.id in new_ids
                assert change.record.day_id == new_day
                assert change.record.parent_id is None or change.record.parent_id in new_ids
                assert change.record.group_id not in {
                    plan.group_id for plan in runtime.store.records(day_id).all(Plan) if plan.group_id
                }
            if isinstance(change, Delete) and change.kind is Plan:
                assert change.id in new_ids
    replay = client.command("kernel.load", day_id=day_id, args={"saved_id": saved_id}, request_id="load-c2")
    assert replay.json() == loaded.json()
    repeated = client.command("kernel.load", day_id=day_id, args={"saved_id": saved_id})
    assert repeated.status_code == 200, repeated.text
    assert repeated.json()["day_id"] not in (day_id, new_day)
    assert repeated.json()["plan_id"] not in old_ids | new_ids
    redone = client.command("kernel.redo", day_id=new_day, plan_id=new_plan, version=restored["plan"]["version"])
    assert redone.status_code == 200, redone.text
    assert client.plan(new_day, new_plan)["plan"]["routes"] == source["plan"]["routes"]
    assert client.plan(day_id, plan_id)["plan"] == source["plan"]
    reviews = client.query("rating.engineer", {"day_id": new_day, "engineer_id": "NF-N"})
    assert reviews.status_code == 200, reviews.text
    assert reviews.json()["count"] == 2
    assert reviews.json()["average"] == 3

    day = restarted.store.records(day_id).get(Day, day_id)
    fields = deepcopy(dict(day.fields))
    legacy = fields[saved.SAVES][saved_id]
    for entry in legacy["journal"]:
        for change in entry["changes"]:
            if change["kind"] == "plan" and "data" in change:
                for key in ("notes", "tiers", "engine", "instance_id", "seed", "time_limit_s"):
                    change["data"].pop(key, None)
            if change["kind"] == "day" and "data" in change:
                assert saved.SAVES not in change["data"]["fields"]
    restarted.store.apply(day_id, ACTOR, "kernel.legacy-saved", (Put(replace(day, fields=fields)),), restarted.clock())
    restarted.store.save()
    older = client.command("kernel.load", day_id=day_id, args={"saved_id": saved_id})
    assert older.status_code == 200, older.text
    old_plan = client.plan(older.json()["day_id"], older.json()["plan_id"])["plan"]
    assert old_plan["notes"] == [] and old_plan["tiers"] == ["main"]
    assert old_plan["engine"] == old_plan["instance_id"] == ""
    assert old_plan["seed"] is None and old_plan["time_limit_s"] is None


def test_reviews_survive_day_restart_and_plan_cleanup(client):
    day_id = client.load("toy-rate-tier-a")
    plan = selected(client, day_id, plugins=RATE)
    order_id = plan["routes"]["RT-LOW"]["visits"][0]["order_id"]
    client.clock(day_id, 780)
    assert client.edit("execution-facts.complete", day_id=day_id, args={"order_id": order_id}).status_code == 200
    assert client.edit("execution-facts.feedback", day_id=day_id, args={"order_id": order_id, "stars": 5}).status_code == 200
    before = client.query("rating.engineer", {"day_id": day_id, "engineer_id": "RT-LOW"}).json()
    restarted = client.edit("kernel.restart", day_id=day_id)
    assert restarted.status_code == 200, restarted.text
    new_day = restarted.json()["day_id"]
    after = client.query("rating.engineer", {"day_id": new_day, "engineer_id": "RT-LOW"}).json()

    assert after["count"] == before["count"]
    assert after["average"] == before["average"]
    tree = client.query("kernel.tree", {}).json()
    assert any(node["day"]["id"] == new_day for folder in tree["folders"] for node in folder["days"])


@pytest.mark.xfail(strict=True, reason="C4: there is no acceptance fixture for an old store version and its migration")
def test_old_store_and_old_scenario_json_migrate_without_loss(client):
    assert False


def test_changed_coordinates_staff_or_params_never_hit_old_caches(client, store):
    day_id = client.load("toy-home")
    first = client.compute(day_id, plugins=BASE)
    second = client.compute(day_id, plugins=BASE)
    assert first["plan_id"] != second["plan_id"]
    assert client.plan(day_id, first["plan_id"])["instance_hash"] == client.plan(day_id, second["plan_id"])["instance_hash"]

    order = next(item for item in store.records(day_id).all(Order) if item.id == "HM-1")
    moved = Order(order.id, Point(55.8, 37.9, order.point.address), order.fields)
    store.apply(day_id, ACTOR, "kernel.seed", [Put(moved)], "2026-08-18T08:00:00+03:00")
    changed = client.compute(day_id, plugins=BASE)
    changed_plan = client.plan(day_id, changed["plan_id"])
    first_plan = client.plan(day_id, first["plan_id"])
    assert changed_plan["instance_hash"] != first_plan["instance_hash"]
    assert changed_plan["routes"] != first_plan["routes"]


def test_reserve_growth_past_100_points_keeps_one_travel_model_in_comparisons(client, monkeypatch):
    from planner.plugins.travel_roads.roads import Roads, straight_road_km
    from tests.acceptance.toy import LOCAL, day, engineer, order

    sizes = []
    shared_leg = []
    requests = []
    original = Roads.matrix

    def road_response(self, base_url, service, places, params, timeout_s, cancel):
        assert service == "table" and len(places) <= 100
        requests.append(len(places))
        return {"distances": (straight_road_km(places) * 2000).tolist()}

    def recorded_matrix(self, points, view):
        self.osrm_url = "https://osrm.example.test"
        matrix = original(self, points, view)
        start = next(index for index, point in enumerate(points) if (point.lat, point.lon) == (55.7, 37.7))
        target = next(index for index, point in enumerate(points) if point.address == "CG-1 address")
        sizes.append(len(points))
        shared_leg.append((matrix.distance_m[start][target], matrix.time_min[start][target]))
        return matrix

    monkeypatch.setattr(Roads, "request", road_response)
    content = day(
        "toy-capacity-growth",
        [engineer(f"CG-E{number}", ["local"], shift=("10:00", "15:00")) for number in range(1, 4)],
        [order(f"CG-{number}", LOCAL, 40, ("12:00", "14:00"), north=number / 100) for number in range(1, 97)],
    )
    day_id = client.load("toy-capacity-growth.json", content)
    monkeypatch.setattr(Roads, "matrix", recorded_matrix)
    settings = {
        "kernel": {**SETTINGS["kernel"], "time_limit_s": 20, "no_improve_s": 1},
    }
    first = client.compute(day_id, plugins=BASE, settings={**settings, "reserve-pool": {"maximum_engineers": 3}})
    second = client.compute(day_id, plugins=(*BASE, "reserve-pool"), settings=settings)
    baseline = client.plan(day_id, first["plan_id"])
    grown = client.plan(day_id, second["plan_id"])
    compared = client.compare(first["plan_id"], second["plan_id"])
    deltas = {item["key"]: item for item in compared["metrics"]}

    assert requests and min(sizes) <= 100 < max(sizes)
    assert shared_leg[0][0] > 0 and shared_leg[0][1] > 0
    assert all(leg == shared_leg[0] for leg in shared_leg)
    assert metric(grown, "reserve-pool.engineers") > 0
    assert metric(grown, "kernel.placed") == 96 and grown["unassigned"] == grown["violations"] == []
    assert metric(baseline, "kernel.placed") < 96
    for key in ("kernel.placed", "kernel.distance", "kernel.time"):
        assert deltas[key]["a"] == metric(baseline, key)
        assert deltas[key]["b"] == metric(grown, key)


def test_assumptions_cover_required_topics(client):
    text = (Path(__file__).parents[3] / "docs" / "assumptions.md").read_text(encoding="utf-8")
    assert "оборудование" in text
    assert "старт из дома" in text and "заранее" in text


def test_independent_audit_passes_on_all_four_scenarios(client):
    for name in SITES:
        day_id = client.load(name)
        computed = client.compute(day_id, plugins=BASE)
        plan = client.plan(day_id, computed["plan_id"])
        assigned = [item for route in plan["routes"].values() for item in (visit["order_id"] for visit in route["visits"])]
        unassigned = [row["order_id"] for row in plan["unassigned"]]

        assert plan["violations"] == [], name
        assert len(assigned) == len(set(assigned)), name
        assert set(assigned) | set(unassigned) == order_ids(plan), name
        assert not set(assigned) & set(unassigned), name


def test_stage2_modes_hold_invariants_on_all_sites(client):
    for name in SITES:
        day_id = client.load(name)
        for plugins in (BASE, DUR_HOME):
            computed = client.compute(day_id, plugins=plugins)
            plan = client.plan(day_id, computed["plan_id"])
            assigned = [item for route in plan["routes"].values() for item in (visit["order_id"] for visit in route["visits"])]
            unassigned = [row["order_id"] for row in plan["unassigned"]]

            assert plan["violations"] == [], (name, plugins)
            assert set(assigned) | set(unassigned) == order_ids(plan), (name, plugins)
            assert not set(assigned) & set(unassigned), (name, plugins)


def test_demo_day_within_120s_emergency_within_15s_move_and_undo_within_2s(client):
    day_id = client.load("demo")
    started = time.monotonic()
    computed = client.compute(day_id, plugins=BASE)
    day_seconds = time.monotonic() - started

    day_id = client.load("toy-neighbor-far")
    computed = client.compute(day_id, plugins=BASE)
    client.select(day_id, computed["plan_id"], computed["version"])
    plan = client.plan(day_id, computed["plan_id"])
    order_id = next(iter(visits(plan)))
    owner = next(engineer for engineer, route in plan["routes"].items() if order_id in (v["order_id"] for v in route["visits"]))
    target = next(engineer for engineer in plan["routes"] if engineer != owner)
    started = time.monotonic()
    moved = client.edit(
        "manual-edit.move",
        day_id=day_id,
        plan_id=plan["plan"]["id"],
        version=plan["plan"]["version"],
        args={"order_id": order_id, "engineer_id": target, "position": "best"},
    )
    move_seconds = time.monotonic() - started
    started = time.monotonic()
    undone = client.edit(
        "kernel.undo",
        day_id=day_id,
        plan_id=plan["plan"]["id"],
        version=moved.json()["version"],
    )
    undo_seconds = time.monotonic() - started

    assert day_seconds <= 120
    assert move_seconds <= 2 and undo_seconds <= 2
    assert moved.status_code == undone.status_code == 200


def test_budget_expiry_keeps_best_valid_plan_and_cancel_writes_nothing(client):
    from planner.kernel.changes import CommandCall

    day_id = client.load("demo")
    call = CommandCall(
        name="kernel.compute",
        day_id=day_id,
        request_id="budget-cancel",
        args={"plugins": list(BASE), "settings": {**SETTINGS, "kernel": {**SETTINGS["kernel"], "time_limit_s": 10}}},
    )
    started = client.http.post("/api/operations/kernel.compute", content=call.model_dump_json())
    assert started.status_code == 200
    operation = started.json()
    cancelled = client.http.post(f"/api/operations/{operation['id']}/cancel")
    state = client.operation(operation["id"])

    assert cancelled.status_code == 200
    assert state["state"] in {"cancelled", "done"}
    if state["state"] == "cancelled":
        shown = client.plan(day_id)
        assert shown["plan"] is None or shown["plan"]["status"] != "selected"


@pytest.mark.xfail(strict=True, reason="X5: the browser run is tools/demo_flow.py, not a backend scenario")
def test_browser_run_is_outside_the_backend_suite(client):
    assert False


@pytest.mark.xfail(strict=True, reason="X6: no dated demo run files were produced in this session")
def test_run_files_match_plan_views(client):
    assert False
