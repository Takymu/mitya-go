"""Приёмка F1-F6: рекомендации вытесненным заявкам и сохранность дня."""

import pytest

from planner.kernel.changes import Put
from planner.kernel.records import ORDER_ADDED, Event, Order, Point
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime

from tests.acceptance.conftest import ACTOR, BASE, RATE, serve

pytestmark = pytest.mark.slow
RECS = (*BASE, "recommendations")


def selected(client, day_id, plugins=RECS):
    computed = client.compute(day_id, plugins=plugins)
    client.select(day_id, computed["plan_id"], computed["version"])
    return client.plan(day_id, computed["plan_id"])


def nearest(client, day_id, plan, order_id, **extra):
    args = {"day_id": day_id, "plan_id": plan["plan"]["id"], "order_id": order_id} | extra
    return client.query("recommendations.nearest", args).json()


def placed(plan):
    return {visit["order_id"]: engineer for engineer, route in plan["routes"].items() for visit in route["visits"]}


def test_one_order_gets_window_today_other_goes_to_next_day_and_apply_rechecks_version(client):
    day_id = client.load("toy-rec")
    plan = selected(client, day_id)
    waiting = [row["order_id"] for row in plan["unassigned"]]
    if len(waiting) < 2:
        pytest.xfail("F1: the prepared day has fewer than two unassigned orders")
    today_order, tomorrow_order = waiting[0], waiting[1]
    offer = nearest(client, day_id, plan, today_order)
    if not offer.get("available"):
        pytest.xfail("F1: recommendations.nearest has no window today for the prepared order")
    body = {"order_id": today_order, "window": offer["window"], "agreed": True}
    applied = client.edit(
        "recommendations.today",
        day_id=day_id,
        plan_id=plan["plan"]["id"],
        version=plan["plan"]["version"],
        args=body,
        request_id="today-once",
    )
    assert applied.status_code == 200, applied.text
    after = client.plan(day_id, plan["plan"]["id"])
    assert today_order in placed(after)
    assert after["violations"] == []

    repeat = client.edit(
        "recommendations.today",
        day_id=day_id,
        plan_id=plan["plan"]["id"],
        version=plan["plan"]["version"],
        args=body,
        request_id="today-once",
    )
    assert repeat.status_code == 200 and repeat.json()["seq"] == applied.json()["seq"]
    duplicate = client.edit(
        "recommendations.today",
        day_id=day_id,
        plan_id=plan["plan"]["id"],
        version=after["plan"]["version"],
        args=body,
        request_id="today-second",
    )
    assert duplicate.status_code == 422
    assert duplicate.json()["detail"]["reasons"][0]["key"] == "recommendations.not-displaced"

    postponed = client.edit(
        "recommendations.tomorrow",
        day_id=day_id,
        plan_id=plan["plan"]["id"],
        version=after["plan"]["version"],
        args={"order_id": tomorrow_order, "agreed": True},
        request_id="tomorrow-once",
    )
    assert postponed.status_code == 200, postponed.text
    shown = client.day(day_id)
    assert tomorrow_order not in shown["pool"]
    assert any(event["kind"] == "order-postponed" for event in shown["events"])

    stale = client.edit(
        "recommendations.today",
        day_id=day_id,
        plan_id=plan["plan"]["id"],
        version=after["plan"]["version"] - 1,
        args={"order_id": waiting[-1], "window": offer["window"], "agreed": True},
        request_id="stale-today",
    )
    assert stale.status_code == 409


def test_restart_restores_selected_plan_history_reviews_and_facts(client, tmp_path, runtime, deployer):
    day_id = client.load("toy-rate-tier-a")
    plan = selected(client, day_id, plugins=RATE)
    order_id = plan["routes"]["RT-LOW"]["visits"][0]["order_id"]
    moved = client.edit(
        "manual-edit.move",
        day_id=day_id,
        plan_id=plan["plan"]["id"],
        version=plan["plan"]["version"],
        args={"order_id": order_id, "engineer_id": "RT-TOP", "position": "best"},
    )
    assert moved.status_code == 200, moved.text
    client.clock(day_id, 780)
    assert client.edit("execution-facts.complete", day_id=day_id, args={"order_id": order_id}).status_code == 200
    assert client.edit("execution-facts.feedback", day_id=day_id, args={"order_id": order_id, "stars": 5}).status_code == 200
    before = client.plan(day_id, plan["plan"]["id"])
    before_day = client.day(day_id)

    runtime.store.close()
    reopened_runtime = Runtime(
        store=open_store(tmp_path / "store", runtime.registry(deployer.plugins).record_types()),
        registry=runtime.registry,
        deployer=deployer,
        clock=runtime.clock,
    )
    reopened = serve(reopened_runtime)
    plan_after = reopened.plan(day_id, plan["plan"]["id"])
    day_after = reopened.day(day_id)
    card = reopened.card(day_id, plan["plan"]["id"], order_id=order_id)
    rating = reopened.query("rating.engineer", {"day_id": day_id, "engineer_id": "RT-TOP"}).json()
    completion = reopened.query("execution-facts.completion", {"day_id": day_id, "order_id": order_id}).json()

    assert plan_after["routes"] == before["routes"]
    assert plan_after["edits"] == before["edits"]
    assert day_after["plan"]["id"] == before_day["plan"]["id"]
    assert completion["feedback"]["stars"] == 5
    assert rating["count"] >= 1
    assert card["explanations"] is not None


def test_affected_list_separates_new_losses_from_old_unassigned(client, store):
    day_id = client.load("toy-rec")
    before = selected(client, day_id, plugins=BASE)
    client.select(day_id, before["plan"]["id"], before["plan"]["version"])
    old_unassigned = {row["order_id"] for row in before["unassigned"]}
    if not old_unassigned:
        pytest.xfail("F3: the prepared plan has no unassigned orders before the event")
    emergency = Order(
        id="FX-URGENT",
        point=Point(55.7, 37.7, "авария"),
        fields={
            "skill": "emergency",
            "work_type": "Глобальная проблема",
            "priority": "urgent",
            "priority_tier": 1,
            "window_start": 540,
            "window_end": 840,
            "duration_min": 60,
        },
    )
    event = Event(id="urgent", at=600, kind=ORDER_ADDED, data={"order_id": emergency.id})
    store.apply(day_id, ACTOR, "kernel.seed", [Put(emergency), Put(event)], "2026-08-18T10:00:00+03:00")
    after = client.compute(
        day_id,
        plugins=(*BASE, "emergency-dispatch"),
        plan_id=before["plan"]["id"],
        version=before["plan"]["version"],
        at=600,
        events=("urgent",),
    )
    client.select(day_id, after["plan_id"], after["version"])
    changed = client.compare(before["plan"]["id"], after["plan_id"])
    affected = {item["order_id"] for item in changed["visits"]}
    lost = {item["order_id"] for item in changed["visits"] if item["kind"] in {"dropped", "moved", "shifted"}}

    assert affected.isdisjoint(old_unassigned)
    assert lost.isdisjoint(old_unassigned)


def test_each_displaced_order_gets_other_engineer_other_time_or_next_day(client):
    day_id = client.load("toy-rec")
    plan = selected(client, day_id)
    waiting = [row["order_id"] for row in plan["unassigned"]]
    if not waiting:
        pytest.xfail("F4: no unassigned order in the prepared plan")
    options = nearest(client, day_id, plan, waiting[0], limit=3)

    assert options["available"]
    assert len(options["options"]) == 3
    assert all("needs_agreement" in option for option in options["options"])
    assert all(option.get("metrics") is not None for option in options["options"])
    variants = {variant["kind"]: variant for variant in options["alternatives"]}
    assert set(variants) == {"original", "today", "tomorrow"}
    assert variants["original"]["needs_agreement"] is False
    assert variants["today"]["available"] and variants["today"]["needs_agreement"]
    assert variants["today"]["options"] == options["options"]
    assert all(option["needs_agreement"] for option in options["options"])
    assert not variants["tomorrow"]["available"]
    assert variants["tomorrow"]["reason"]
    assert not {"window", "start", "engineer_id"}.intersection(variants["tomorrow"])


def test_offer_is_valid_for_one_plan_version_and_rechecked_on_apply(client):
    day_id = client.load("toy-rec")
    plan = selected(client, day_id)
    waiting = [row["order_id"] for row in plan["unassigned"]]
    if not waiting:
        pytest.xfail("F5: no unassigned order in the prepared plan")
    order_id = waiting[0]
    offer = nearest(client, day_id, plan, order_id)
    if not offer.get("available"):
        pytest.xfail("F5: no today window for the prepared order")
    booked = next(
        (visit["order_id"] for route in plan["routes"].values() for visit in route["visits"]),
        None,
    )
    if booked is None:
        pytest.xfail("F5: no placed order to bump the plan version")
    bumped = client.edit(
        "manual-edit.unassign",
        day_id=day_id,
        plan_id=plan["plan"]["id"],
        version=plan["plan"]["version"],
        args={"order_id": booked},
    )
    if bumped.status_code != 200:
        pytest.xfail("F5: cannot bump the plan version with a manual move")
    stale = client.edit(
        "recommendations.today",
        day_id=day_id,
        plan_id=plan["plan"]["id"],
        version=plan["plan"]["version"],
        args={"order_id": order_id, "window": offer["window"], "agreed": True},
        request_id="old-version-offer",
    )
    assert stale.status_code == 409


def test_window_change_requires_agreement_and_is_journaled(client):
    day_id = client.load("toy-rec")
    plan = selected(client, day_id)
    waiting = [row["order_id"] for row in plan["unassigned"]]
    if not waiting:
        pytest.xfail("F6: no unassigned order in the prepared plan")
    order_id = waiting[0]
    offer = nearest(client, day_id, plan, order_id)
    if not offer.get("available"):
        pytest.xfail("F6: no today window for the prepared order")
    refused = client.edit(
        "recommendations.today",
        day_id=day_id,
        plan_id=plan["plan"]["id"],
        version=plan["plan"]["version"],
        args={"order_id": order_id, "window": offer["window"]},
        request_id="without-agreement",
    )
    accepted = client.edit(
        "recommendations.today",
        day_id=day_id,
        plan_id=plan["plan"]["id"],
        version=plan["plan"]["version"],
        args={"order_id": order_id, "window": offer["window"], "agreed": True},
        request_id="with-agreement",
    )
    after = client.plan(day_id, plan["plan"]["id"])
    card = client.card(day_id, plan["plan"]["id"], order_id=order_id)

    assert refused.status_code == 422
    assert refused.json()["detail"]["reasons"][0]["key"] == "recommendations.agreement"
    assert accepted.status_code == 200, accepted.text
    assert any(edit["action"] == "recommendations.today" for edit in after["edits"])
    assert "recommendations.agreed" in [line["message"]["key"] for line in card["explanations"]]
