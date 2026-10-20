"""Приёмка S1-S3: защита прошлого, покрытие аварий выше числа заявок и закреплённые заявки."""

import pytest

from tests.acceptance.conftest import BASE, EMG, SETTINGS

pytestmark = pytest.mark.slow
PAST = tuple(item for item in EMG if item != "lunch-break")


def event_plan(client, day_id, plan, plugins=EMG, at=750, event="data-beeline.preset-0", settings=None):
    return client.compute(
        day_id,
        plugins=plugins,
        plan_id=plan["plan"]["id"],
        version=plan["plan"]["version"],
        at=at,
        events=(event,),
        settings=settings,
    )


def visits_of(plan):
    return {visit["order_id"]: visit for route in plan["routes"].values() for visit in route["visits"]}


def timing(visit):
    return {key: visit[key] for key in ("order_id", "depart", "arrive", "start", "finish", "travel_min", "travel_m")}


def test_direct_move_of_done_or_current_visit_is_rejected_after_accident(client):
    day_id = client.load("toy-past")
    first = client.compute(day_id, plugins=PAST)
    client.select(day_id, first["plan_id"], first["version"])
    p0 = client.plan(day_id, first["plan_id"])

    client.clock(day_id, 750)
    fired = client.edit("data-beeline.fire-preset", day_id=day_id, args={"index": 0})
    assert fired.status_code == 200, fired.text
    second = event_plan(client, day_id, p0, plugins=PAST)
    client.select(day_id, second["plan_id"], second["version"])
    p1 = client.plan(day_id, second["plan_id"])
    client.clock(day_id, 751)
    shown = client.day(day_id, 751 * 60)
    frozen = {order for engineer in shown["engineers"].values() for order in (visit["order_id"] for visit in engineer["state"]["done"])}
    future = [order for order in visits_of(p1) if order not in frozen]
    assert frozen and future

    version = p1["plan"]["version"]
    done_order = sorted(frozen)[0]
    holders = {order: engineer for engineer, route in p1["routes"].items() for order in (visit["order_id"] for visit in route["visits"])}
    ordinary = [order for order in future if order != "PS-U"]
    if not ordinary:
        pytest.xfail("S1: after the accident the plan has no ordinary future visit left")
    future_order = ordinary[-1]
    other = next(engineer for engineer in p1["routes"] if engineer != holders[future_order])
    refused_done = client.edit(
        "manual-edit.move",
        day_id=day_id,
        plan_id=p1["plan"]["id"],
        version=version,
        at=751,
        args={"order_id": done_order, "engineer_id": other, "position": "best"},
    )
    unassigned_done = client.edit(
        "manual-edit.unassign",
        day_id=day_id,
        plan_id=p1["plan"]["id"],
        version=version,
        at=751,
        args={"order_id": done_order},
    )
    unchanged = client.plan(day_id, p1["plan"]["id"])
    assert refused_done.status_code == unassigned_done.status_code == 422
    assert unchanged["plan"]["version"] == version

    attempts = [
        client.edit(
            "manual-edit.move",
            day_id=day_id,
            plan_id=p1["plan"]["id"],
            version=version,
            at=751,
            args={"order_id": future_order, "engineer_id": candidate, "position": "best"},
        )
        for candidate in p1["routes"]
        if candidate != holders[future_order]
    ]
    moved = next((response for response in attempts if response.status_code == 200), None)
    if moved is None:
        pytest.xfail("S1: no other engineer can take the future order without a new violation")
    assert moved.status_code == 200, moved.text
    after = client.plan(day_id, p1["plan"]["id"])
    before_visits = visits_of(p1)
    after_visits = visits_of(after)
    for order_id in frozen:
        assert timing(after_visits[order_id]) == timing(before_visits[order_id])
        assert after_visits[order_id]["frozen"] is True

    replanned = client.compute(
        day_id,
        plugins=PAST,
        plan_id=after["plan"]["id"],
        version=after["plan"]["version"],
        at=751,
    )
    recalculated = client.plan(day_id, replanned["plan_id"])
    recalculated_visits = visits_of(recalculated)
    for order_id in frozen:
        assert timing(recalculated_visits[order_id]) == timing(before_visits[order_id])
    assert not [item for item in recalculated["violations"] if item["message"]["key"] == "kernel.violation.capacity"]


def test_emergency_coverage_beats_total_orders_in_compare_and_variants(client):
    day_id = client.load("toy-tier-conflict")
    settings = {**SETTINGS, "reserve-pool": {"maximum_engineers": 1}}
    many = client.compute(day_id, plugins=BASE, settings=settings)
    client.select(day_id, many["plan_id"], many["version"])
    before = client.plan(day_id, many["plan_id"])
    client.clock(day_id, 600)
    fired = client.edit("data-beeline.fire-preset", day_id=day_id, args={"index": 0})
    assert fired.status_code == 200, fired.text
    fewer = event_plan(client, day_id, before, at=600, settings=settings)
    client.select(day_id, fewer["plan_id"], fewer["version"])
    covered = client.plan(day_id, fewer["plan_id"])

    compared = client.compare(many["plan_id"], fewer["plan_id"])
    by_key = {item["key"]: item for item in compared["metrics"]}

    assert covered["plan"]["tiers"][0] == "emergency"
    assert by_key["coverage-tiers.emergency"]["verdict"] == "better"
    assert by_key["kernel.placed"]["verdict"] == "worse"
    assert not covered["violations"]


def test_pin_survives_replan_and_conflict_with_emergency_is_shown(client):
    day_id = client.load("toy-tier-conflict")
    start = client.compute(day_id, plugins=BASE)
    client.select(day_id, start["plan_id"], start["version"])
    p0 = client.plan(day_id, start["plan_id"])
    pinned_order = next(iter(visits_of(p0)))

    pinned = client.edit("manual-edit.pin", day_id=day_id, args={"order_id": pinned_order})
    assert pinned.status_code == 200, pinned.text
    client.clock(day_id, 600)
    fired = client.edit("data-beeline.fire-preset", day_id=day_id, args={"index": 0})
    assert fired.status_code == 200, fired.text
    after_event = event_plan(client, day_id, p0, at=600)
    client.select(day_id, after_event["plan_id"], after_event["version"])
    shown = client.plan(day_id, after_event["plan_id"])
    card = client.card(day_id, after_event["plan_id"], order_id=pinned_order)

    assert shown["violations"] == []
    assert pinned_order in visits_of(shown) or pinned_order in [row["order_id"] for row in shown["unassigned"]]
    if pinned_order in [row["order_id"] for row in shown["unassigned"]]:
        reason = next(row["reason"] for row in shown["unassigned"] if row["order_id"] == pinned_order)
        assert reason["key"] == "manual-edit.pin.not-placed"
        assert any(line["message"]["key"] == "manual-edit.pin.emergency" for line in card["explanations"])

    unpinned = client.edit("manual-edit.unpin", day_id=day_id, args={"order_id": pinned_order})
    assert unpinned.status_code == 200, unpinned.text
    again = client.compute(
        day_id,
        plugins=EMG,
        plan_id=shown["plan"]["id"],
        version=shown["plan"]["version"],
        at=600,
    )
    final = client.plan(day_id, again["plan_id"])
    assert final["violations"] == []
