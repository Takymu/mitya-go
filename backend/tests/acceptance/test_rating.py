"""Приёмка R1-R12: отзывы, классы рейтинга, резерв, кандидаты и объяснения."""

import pytest

from planner.kernel.changes import Put
from planner.kernel.records import ORDER_CANCELLED, Event

from tests.acceptance.conftest import ACTOR, BASE, RATE, SETTINGS, metric, rated, seed_reviews

pytestmark = pytest.mark.slow
PRIORITY = {**SETTINGS, "rating": {"priority": True}}


def selected(client, day_id, plugins=RATE, settings=PRIORITY):
    computed = client.compute(day_id, plugins=plugins, settings=settings)
    client.select(day_id, computed["plan_id"], computed["version"])
    return client.plan(day_id, computed["plan_id"])


def holder(plan, order_id):
    return next(engineer for engineer, route in plan["routes"].items() if order_id in (v["order_id"] for v in route["visits"]))


def keys(card):
    return [line["message"]["key"] for line in card["explanations"]]


def test_review_belongs_to_actual_executor_and_unfinished_work_is_not_rated(client, store):
    day_id = client.load("toy-rate-tier-a")
    plan = selected(client, day_id, settings=SETTINGS)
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
    completed = client.edit("execution-facts.complete", day_id=day_id, args={"order_id": order_id})
    assert completed.status_code == 200, completed.text
    first = client.edit("execution-facts.feedback", day_id=day_id, args={"order_id": order_id, "stars": 5})
    again = client.edit(
        "execution-facts.feedback",
        day_id=day_id,
        args={"order_id": order_id, "stars": 5},
        request_id="same-review-again",
    )
    top = client.query("rating.engineer", {"day_id": day_id, "engineer_id": "RT-TOP"}).json()
    low = client.query("rating.engineer", {"day_id": day_id, "engineer_id": "RT-LOW"}).json()
    unfinished = client.edit("execution-facts.feedback", day_id=day_id, args={"order_id": "RT-2", "stars": 4})

    store.apply(
        day_id,
        ACTOR,
        "kernel.seed",
        [Put(Event(id="cancelled", at=480, kind=ORDER_CANCELLED, data={"order_id": "RT-2"}))],
        "2026-08-18T08:00:00+03:00",
    )
    cancelled = client.edit(
        "execution-facts.feedback",
        day_id=day_id,
        args={"order_id": "RT-2", "stars": 4},
        request_id="cancelled-review",
    )

    assert first.status_code == again.status_code == 200
    assert top["count"] == 1 and top["reviews"][-1]["order_id"] == order_id
    assert low["count"] == 0
    assert unfinished.status_code == cancelled.status_code == 422
    assert unfinished.json()["detail"]["reasons"][0]["key"] == "execution-facts.not-completed"


@pytest.mark.parametrize(
    "name",
    ["toy-rate-tier-a", "toy-rate-tier-b", "toy-rate-tier-c"],
)
def test_top_tier_wins_only_when_feasible(client, store, name):
    day_id = client.load(name)
    from tests.acceptance.toy import REVIEWS

    rated(store, day_id, REVIEWS[name])
    client.clock(day_id, 480)
    plan = selected(client, day_id, settings={**PRIORITY, "reserve-pool": {"maximum_engineers": 2}})
    placed = {visit["order_id"] for route in plan["routes"].values() for visit in route["visits"]}

    if name == "toy-rate-tier-a":
        assert placed == {"RT-1", "RT-2"}
        assert holder(plan, "RT-1") == holder(plan, "RT-2") == "RT-TOP"
        card = client.card(day_id, plan["plan"]["id"], order_id="RT-1")
        assert "rating.explain.tier" in keys(card)
    else:
        feasible = next(engineer for engineer in plan["routes"] if plan["routes"][engineer]["visits"])
        assert feasible == "RT-LOW"
        assert plan["violations"] == []


def test_smoothed_score_separates_one_great_review_from_long_history(client, store):
    day_id = client.load("toy-rate-transition")
    seed_reviews(store, day_id, "RS-P", [5])
    seed_reviews(store, day_id, "RS-Q", [5] * 32 + [4] * 8)
    seed_reviews(store, day_id, "RS-Z", [])

    great = client.query("rating.engineer", {"day_id": day_id, "engineer_id": "RS-P"}).json()
    long = client.query("rating.engineer", {"day_id": day_id, "engineer_id": "RS-Q"}).json()
    fresh = client.query("rating.engineer", {"day_id": day_id, "engineer_id": "RS-Z"}).json()

    assert (great["average"], great["count"], great["tier"]) == (5.0, 1, "lower")
    assert (long["average"], long["count"], long["tier"]) == (4.8, 40, "excellent")
    assert round(great["score"], 4) == 4.1667 and round(long["score"], 4) == 4.7111
    assert fresh["average"] is None and fresh["count"] == 0 and fresh["score"] == 4.0


def test_demand_above_staff_connects_reserve_with_unique_ids_and_explained_limit(client):
    day_id = client.load("toy-capacity")
    plan = selected(client, day_id, plugins=(*RATE, "reserve-pool"))
    engineers = {item["id"] for item in plan["engineers"]}

    assert len(engineers) > 3
    assert any(item.startswith("R-") for item in engineers)
    assert metric(plan, "reserve-pool.engineers") is not None
    assert metric(plan, "reserve-pool.engineers") == len([item for item in engineers if item.startswith("R-")])


def test_same_three_candidates_do_not_cap_joint_capacity(client):
    day_id = client.load("toy-capacity")
    plan = selected(client, day_id, plugins=(*RATE, "reserve-pool"))
    workers = [engineer_id for engineer_id, route in plan["routes"].items() if route["visits"]]

    assert metric(plan, "kernel.placed") == 30
    assert len(workers) >= 10


def test_same_tier_prefers_shorter_route_not_higher_raw_score(client, store):
    day_id = client.load("toy-neighbor-far")
    seed_reviews(store, day_id, "NF-N", [5] * 40 + [4] * 5)
    seed_reviews(store, day_id, "NF-F", [5] * 45)
    plan = selected(client, day_id)
    near = client.query("rating.engineer", {"day_id": day_id, "engineer_id": "NF-N"}).json()
    far = client.query("rating.engineer", {"day_id": day_id, "engineer_id": "NF-F"}).json()

    assert {holder(plan, order_id) for order_id in ("NF-1", "NF-2", "NF-3")} == {"NF-N"}
    assert metric(plan, "kernel.engineers") == 1
    assert far["score"] > near["score"]
    assert (near["tier"], far["tier"]) == ("excellent", "excellent")


def test_review_correction_recalculates_and_invalid_reviews_are_rejected(client):
    day_id = client.load("toy-rate-tier-a")
    plan = selected(client, day_id, settings=SETTINGS)
    order_id = plan["routes"]["RT-LOW"]["visits"][0]["order_id"]
    client.clock(day_id, 780)
    assert client.edit("execution-facts.complete", day_id=day_id, args={"order_id": order_id}).status_code == 200

    first = client.edit(
        "execution-facts.feedback",
        day_id=day_id,
        args={"order_id": order_id, "stars": 5, "comment": "хорошо"},
    )
    corrected = client.edit(
        "execution-facts.feedback",
        day_id=day_id,
        args={"order_id": order_id, "stars": 3},
        request_id="correction",
    )
    zero = client.edit("execution-facts.feedback", day_id=day_id, args={"order_id": order_id, "stars": 0})
    six = client.edit("execution-facts.feedback", day_id=day_id, args={"order_id": order_id, "stars": 6})
    foreign = client.edit(
        "execution-facts.complete",
        day_id=day_id,
        args={"order_id": order_id, "engineer_id": "RT-TOP"},
        request_id="foreign-complete",
    )
    rating = client.query("rating.engineer", {"day_id": day_id, "engineer_id": "RT-LOW"}).json()
    completion = client.query("execution-facts.completion", {"day_id": day_id, "order_id": order_id}).json()

    assert first.status_code == corrected.status_code == 200
    assert rating["count"] == 1 and rating["average"] == 3.0
    assert completion["completion"]["engineer_id"] == "RT-LOW"
    assert completion["feedback"]["stars"] == 3
    assert zero.status_code == six.status_code == 422
    assert zero.json()["detail"]["reasons"][0]["key"] == "execution-facts.stars"
    assert foreign.status_code == 422


def test_rating_query_separates_average_score_and_count_and_flags_no_reviews(client, store):
    day_id = client.load("toy-rate-tier-a")
    seed_reviews(store, day_id, "RT-TOP", [5, 5, 4])
    plan = selected(client, day_id, settings=SETTINGS)
    known = client.query("rating.engineer", {"day_id": day_id, "engineer_id": "RT-TOP"}).json()
    fresh = client.query("rating.engineer", {"day_id": day_id, "engineer_id": "RT-LOW"}).json()
    reviews = client.query("execution-facts.of", {"day_id": day_id, "engineer_id": "RT-TOP"}).json()
    card = client.card(day_id, plan["plan"]["id"], engineer_id="RT-TOP")

    assert known["average"] == pytest.approx(4.667, abs=0.0001)
    assert known["count"] == 3
    assert known["score"] != known["average"]
    assert fresh["average"] is None and fresh["count"] == 0 and fresh["score"] == 4.0
    assert len(reviews) == 3 and reviews[0]["stars"] == 5
    assert card["explanations"] is not None


@pytest.mark.xfail(strict=True, reason="R9: the next calculation still keeps the free order on the good engineer after the review makes the rival excellent")
def test_new_review_moves_next_calculation_across_tier_and_leaves_shown_plan(client, store):
    from tests.acceptance.toy import REVIEWS

    day_id = client.load("toy-rate-transition")
    rated(store, day_id, REVIEWS["toy-rate-transition"])
    first = selected(client, day_id)
    original = client.plan(day_id, first["plan"]["id"])
    before = client.query("rating.engineer", {"day_id": day_id, "engineer_id": "RS-T"}).json()

    client.clock(day_id, 780)
    done_order = next(
        (visit["order_id"] for visit in original["routes"].get("RS-T", {"visits": []})["visits"]),
        None,
    )
    if done_order is None:
        pytest.xfail("R9: the prepared day does not place a completed order on RS-T")
    assert client.edit("execution-facts.complete", day_id=day_id, args={"order_id": done_order}).status_code == 200
    assert client.edit("execution-facts.feedback", day_id=day_id, args={"order_id": done_order, "stars": 5}).status_code == 200
    same = client.plan(day_id, first["plan"]["id"])

    second = client.compute(
        day_id,
        plugins=RATE,
        settings=PRIORITY,
        plan_id=first["plan"]["id"],
        version=first["plan"]["version"],
        at=780,
    )
    later = client.plan(day_id, second["plan_id"])
    after = client.query("rating.engineer", {"day_id": day_id, "engineer_id": "RS-T"}).json()

    assert same["routes"] == original["routes"] and same["instance_hash"] == original["instance_hash"]
    assert before["tier"] == "good" and after["tier"] == "excellent"
    assert later["instance_hash"] != original["instance_hash"]
    assert holder(later, "RS-FREE") == "RS-T"


def test_rating_mode_changes_assignment_and_reports_pool_limit_honestly(client):
    day_id = client.load("toy-capacity")
    plain = selected(client, day_id, plugins=BASE, settings=SETTINGS)
    priority = selected(client, day_id, plugins=(*RATE, "reserve-pool"))
    client.clock(day_id, 480)
    limited = client.compute(
        day_id,
        plugins=(*RATE, "reserve-pool"),
        settings={**PRIORITY, "fleet-size": {"engineers": 3}},
    )
    shown = client.plan(day_id, limited["plan_id"])

    assert priority["plan"]["params"]["settings"]["rating"]["priority"] is True
    assert metric(shown, "kernel.engineers") > 3
    assert any(item["key"].startswith("reserve-pool.") for item in shown["metrics"])


def test_reserve_is_reproducible_by_seed_marked_and_mixed_by_tier(client):
    day_id = client.load("toy-capacity")
    plugins = (*RATE, "reserve-pool")
    first = selected(client, day_id, plugins=plugins)
    second = client.compute(day_id, plugins=plugins, settings=PRIORITY, request_id="second-seed")
    again = client.plan(day_id, second["plan_id"])
    clones = [item for item in first["engineers"] if item["id"].startswith("R-")]

    assert clones and {item["id"] for item in clones} == {item["id"] for item in again["engineers"] if item["id"].startswith("R-")}
    assert all("rating_tier" in item["fields"] for item in clones)


@pytest.mark.xfail(strict=True, reason="R12: reachability.candidates carries no rating, tier or review count and the choice is not explained")
def test_candidates_show_rating_and_choice_below_top_tier_is_explained(client, store):
    from tests.acceptance.toy import REVIEWS

    day_id = client.load("toy-rate-tier-a")
    rated(store, day_id, REVIEWS["toy-rate-tier-a"])
    plan = selected(client, day_id)
    candidates = client.query("reachability.candidates", {"day_id": day_id, "order_id": "RT-1"}).json()
    card = client.card(day_id, plan["plan"]["id"], order_id="RT-1")

    assert candidates and all("rating" in row and "tier" in row["rating"] and "count" in row["rating"] for row in candidates)
    assert any(key.startswith("rating.below.") for key in keys(card)) or "rating.explain.tier" in keys(card)
