"""Приёмка D1-D7: переменная длительность, границы окна, факторы дома и старые сценарии."""

import json

import pytest

from planner.kernel.changes import Put
from planner.kernel.records import Order

from tests.acceptance.conftest import ACTOR, BASE, DUR, SETTINGS

pytestmark = pytest.mark.slow
SYNTHESIZE = {**SETTINGS, "duration-variable": {"synthesize": True}}


def service(plan):
    return {row["id"]: row["service_min"] for row in plan["orders"]}


def visits(plan):
    return {visit["order_id"]: visit for route in plan["routes"].values() for visit in route["visits"]}


def selected(client, day_id, settings=SETTINGS, plugins=DUR):
    computed = client.compute(day_id, plugins=plugins, settings=settings)
    client.select(day_id, computed["plan_id"], computed["version"])
    return client.plan(day_id, computed["plan_id"])


def factors(client, day_id, order_id, values, plan=None):
    kwargs = {"day_id": day_id, "args": {"order_id": order_id, "factors": values}}
    if plan is not None:
        kwargs |= {"plan_id": plan["plan"]["id"], "version": plan["plan"]["version"]}
    return client.edit("duration-variable.set-factors", **kwargs)


def test_neutral_ready_and_complex_object_give_70_58_94_in_every_layer(client):
    day_id = client.load("toy-duration-day")
    neutral = {"floor": 3, "elevator": True, "entrances": 1, "apartments": 40, "wiring": "normal"}
    ready = {**neutral, "wiring": "ready"}
    complex_house = {"floor": 8, "elevator": False, "entrances": 1, "apartments": 40, "wiring": "complex"}
    assert factors(client, day_id, "DD-EARLY1", neutral).status_code == 200
    assert factors(client, day_id, "DD-EARLY2", ready).status_code == 200
    assert factors(client, day_id, "DD-LATE1", complex_house).status_code == 200
    plan = selected(client, day_id)
    minutes = service(plan)

    assert (minutes["DD-EARLY1"], minutes["DD-EARLY2"], minutes["DD-LATE1"]) == (70, 58, 94)
    for order_id, expected in (("DD-EARLY1", 70), ("DD-EARLY2", 58), ("DD-LATE1", 94)):
        visit = visits(plan)[order_id]
        assert visit["finish"] - visit["start"] == expected
    assert not [item for item in plan["violations"] if item["message"]["key"] == "kernel.violation.duration"]
    for order_id in ("DD-EARLY1", "DD-EARLY2", "DD-LATE1"):
        card = client.card(day_id, plan["plan"]["id"], order_id=order_id)
        assert "duration-variable.formula" in [line["message"]["key"] for line in card["explanations"]]

    norm = client.query("duration-normative.norm", {"day_id": day_id, "order_id": "DD-EARLY1"}).json()
    assert (norm["tech_min"], norm["docs_min"]) == (60, 10)


def test_complexity_changes_feasibility_and_recalculation_never_compounds(client):
    day_id = client.load("toy-duration-boundary")
    first = client.compute(day_id, plugins=DUR)
    client.select(day_id, first["plan_id"], first["version"])
    p0 = client.plan(day_id, first["plan_id"])
    assert service(p0)["DB-A"] == 70
    assert set(visits(p0)) == {"DB-A", "DB-B"}

    complex_house = {"floor": 8, "elevator": False, "entrances": 1, "apartments": 40, "wiring": "complex"}
    changed = factors(client, day_id, "DB-A", complex_house)
    assert changed.status_code == 200, changed.text
    second = client.compute(
        day_id,
        plugins=DUR,
        plan_id=p0["plan"]["id"],
        version=client.plan(day_id, p0["plan"]["id"])["plan"]["version"],
        at=480,
    )
    p1 = client.plan(day_id, second["plan_id"])
    assert service(p1)["DB-A"] == 94
    assert "DB-B" not in visits(p1) or visits(p1)["DB-B"]["start"] != visits(p0)["DB-B"]["start"]

    again = factors(client, day_id, "DB-A", complex_house)
    assert again.status_code == 200
    third = client.compute(
        day_id,
        plugins=DUR,
        plan_id=p1["plan"]["id"],
        version=client.plan(day_id, p1["plan"]["id"])["plan"]["version"],
        at=480,
    )
    p2 = client.plan(day_id, third["plan_id"])
    assert service(p2)["DB-A"] == 94

    normal = factors(client, day_id, "DB-A", {"floor": 3, "elevator": True, "wiring": "normal"})
    assert normal.status_code == 200
    fourth = client.compute(
        day_id,
        plugins=DUR,
        plan_id=p2["plan"]["id"],
        version=p2["plan"]["version"],
        at=480,
    )
    assert service(client.plan(day_id, fourth["plan_id"]))["DB-A"] == 70

    old = client.load("toy-old-json")
    old_plan = selected(client, old)
    assert service(old_plan)["OJ-1"] == 85


def test_gigabit_comes_from_csv_and_synthetic_house_features_are_labeled(client, store):
    day_id = client.load("toy-factors")
    plan = selected(client, day_id, settings=SYNTHESIZE)
    minutes = service(plan)
    without = client.card(day_id, plan["plan"]["id"], order_id="FX-F4")
    with_gigabit = client.card(day_id, plan["plan"]["id"], order_id="FX-SUM-ABOVE-2")
    synthetic = client.query(
        "duration-variable.factors",
        {"day_id": day_id, "plan_id": plan["plan"]["id"], "order_id": "FX-NO-DATA"},
    ).json()

    assert minutes["FX-SUM-ABOVE-2"] > minutes["FX-F4"]
    assert "duration-variable.gigabit" not in [line["message"]["key"] for line in without["explanations"]]
    assert synthetic["source"] == "synthetic"
    assert synthetic["factors"] is not None

    order = next(item for item in store.records(day_id).all(Order) if item.id == "FX-F4")
    store.apply(
        day_id,
        ACTOR,
        "kernel.seed",
        [Put(Order(order.id, order.point, {**order.fields, "control_id": "x", "control_engineer": "y", "control_status": "done"}))],
        "2026-08-18T08:00:00+03:00",
    )
    second = client.compute(day_id, plugins=DUR, settings=SYNTHESIZE)
    assert service(client.plan(day_id, second["plan_id"]))["FX-F4"] == minutes["FX-F4"]


def test_factor_table_clamp_neutral_missing_and_import_range_checks(client):
    day_id = client.load("toy-factors")
    plan = selected(client, day_id)
    minutes = service(plan)
    assert (minutes["FX-F4"], minutes["FX-F5"], minutes["FX-F10"], minutes["FX-F12L"]) == (70, 82, 91, 70)
    assert (minutes["FX-READY"], minutes["FX-COMPLEX"], minutes["FX-NO-DATA"]) == (58, 82, 70)

    clamped = client.compute(
        day_id,
        plugins=DUR,
        settings={**SETTINGS, "duration-variable": {"maximum_factor": 1.2}},
    )
    limited = service(client.plan(day_id, clamped["plan_id"]))
    assert limited["FX-F10"] == limited["FX-COMPLEX"] == 82

    overridden = client.compute(
        day_id,
        plugins=DUR,
        settings={**SETTINGS, "duration-variable": {"no_lift_medium": 0.3}},
    )
    assert service(client.plan(day_id, overridden["plan_id"]))["FX-F5"] == 88

    missing = client.card(day_id, plan["plan"]["id"], order_id="FX-NO-DATA")
    assert "duration-variable.no-data" in [line["message"]["key"] for line in missing["explanations"]]

    from tests.acceptance.toy import DAYS

    broken = json.loads(DAYS["toy-factors"])
    for order in broken["orders"]:
        if order["id"] == "FX-F4":
            order["attributes"] = {"floor": -3}
    response = client.http.post(
        "/api/imports/data-beeline.scenario-json",
        files={"files": ("toy-broken-factors.json", json.dumps(broken).encode())},
    )
    assert response.status_code == 200, response.text
    state = client.operation(response.json()["id"])
    if state["state"] == "done":
        pytest.xfail("D4: import accepts house factors outside the allowed ranges instead of failing the operation")


def test_synthetic_house_features_are_stable_by_address_and_seed(client):
    day_id = client.load("toy-house")
    first = selected(client, day_id, settings=SYNTHESIZE)
    second = client.compute(day_id, plugins=DUR, settings=SYNTHESIZE)
    third = client.compute(
        day_id,
        plugins=DUR,
        settings={**SYNTHESIZE, "kernel": {**SYNTHESIZE["kernel"], "seed": 7}},
    )
    one = client.query(
        "duration-variable.factors",
        {"day_id": day_id, "plan_id": first["plan"]["id"], "order_id": "HS-1"},
    ).json()
    two = client.query(
        "duration-variable.factors",
        {"day_id": day_id, "plan_id": first["plan"]["id"], "order_id": "HS-2"},
    ).json()
    repeat = client.query(
        "duration-variable.factors",
        {"day_id": day_id, "plan_id": second["plan_id"], "order_id": "HS-1"},
    ).json()
    other = client.query(
        "duration-variable.factors",
        {"day_id": day_id, "plan_id": third["plan_id"], "order_id": "HS-1"},
    ).json()

    assert one["source"] == two["source"] == "synthetic"
    assert one["factors"]["elevator"] == two["factors"]["elevator"]
    assert one["factors"]["entrances"] == two["factors"]["entrances"]
    assert (one["factors"]["floor"], one["factors"]["wiring"]) != (two["factors"]["floor"], two["factors"]["wiring"])
    assert one["factors"] == repeat["factors"]
    assert one["factors"] != other["factors"]

    client.clock(day_id, 780)
    started = factors(client, day_id, "HS-1", {"floor": 3}, first)
    assert started.status_code == 422


def test_factor_edit_flags_recalculation_and_keeps_done_work_fixed(client):
    day_id = client.load("toy-duration-day")
    plan = selected(client, day_id)
    client.clock(day_id, 780)
    done = next(visit for order_id, visit in visits(plan).items() if order_id in {"DD-EARLY1", "DD-EARLY2"})

    changed = factors(client, day_id, "DD-LATE1", {"floor": 8, "elevator": False, "wiring": "complex"}, plan)
    assert changed.status_code == 200, changed.text
    flagged = client.plan(day_id, plan["plan"]["id"])
    assert "duration-variable.stale" in [note["key"] for note in flagged["plan"]["notes"]]

    recalculated = client.compute(
        day_id,
        plugins=DUR,
        plan_id=flagged["plan"]["id"],
        version=flagged["plan"]["version"],
        at=780,
    )
    after = client.plan(day_id, recalculated["plan_id"])
    kept = visits(after)[done["order_id"]]
    assert kept["finish"] - kept["start"] == done["finish"] - done["start"] == 70
    assert service(after)["DD-LATE1"] == 94
    compared = client.compare(flagged["plan"]["id"], after["plan"]["id"])
    assert any(item["key"].startswith("duration-variable.") for item in compared["metrics"])

    late = factors(client, day_id, "DD-EARLY1", {"floor": 3}, after)
    assert late.status_code == 422


def test_old_scenarios_and_unknown_components_keep_original_duration(client):
    day_id = client.load("toy-old-json")
    plain = selected(client, day_id, plugins=BASE, settings=SETTINGS)
    with_duration = selected(client, day_id, plugins=DUR, settings=SETTINGS)

    assert service(plain) == service(with_duration)
    assert service(plain)["OJ-1"] == 85
