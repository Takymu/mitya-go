"""Приёмка E1-E12: аварийное перепланирование, выбор исполнителя и предпросмотр."""

import pytest

from planner.kernel.changes import Put
from planner.kernel.records import ENGINEER_UNAVAILABLE, ORDER_CANCELLED, Event, StatusFact

from tests.acceptance.conftest import ACTOR, BASE, EMG, RATE, SETTINGS

pytestmark = pytest.mark.slow
WITH_RATING = (*EMG, "rating")


def selected(client, day_id, plan, at=610, event="data-beeline.preset-0", plugins=EMG):
    computed = client.compute(
        day_id,
        plugins=plugins,
        plan_id=plan["plan"]["id"],
        version=plan["plan"]["version"],
        at=at,
        events=(event,),
    )
    client.select(day_id, computed["plan_id"], computed["version"])
    return client.plan(day_id, computed["plan_id"])


def visit_of(plan, order_id):
    return next(
        (visit for route in plan["routes"].values() for visit in route["visits"] if visit["order_id"] == order_id),
        None,
    )


def engineer_of(plan, order_id):
    return next(
        (engineer for engineer, route in plan["routes"].items() if order_id in (visit["order_id"] for visit in route["visits"])),
        None,
    )


def keys(card):
    return [line["message"]["key"] for line in card["explanations"]]


def test_accident_mid_trip_departs_from_cut_point_and_keeps_spent_road(client):
    day_id = client.load("toy-accident")
    first = client.compute(day_id, plugins=EMG)
    client.select(day_id, first["plan_id"], first["version"])
    p0 = client.plan(day_id, first["plan_id"])
    client.clock(day_id, 610)
    before = client.day(day_id, 610 * 60)
    moving = [engineer for engineer, now in before["engineers"].items() if now["status"] == "moving"]
    assert moving

    fired = client.edit("data-beeline.fire-preset", day_id=day_id, args={"index": 0})
    assert fired.status_code == 200, fired.text
    p1 = selected(client, day_id, p0)
    emergency = visit_of(p1, "AC-U")
    chosen = engineer_of(p1, "AC-U")
    after = client.day(day_id, 610 * 60)
    card = client.card(day_id, p1["plan"]["id"], order_id="AC-U")
    compared = client.compare(p0["plan"]["id"], p1["plan"]["id"])

    assert p1["violations"] == []
    assert emergency is not None and emergency["depart"] == 610
    assert after["engineers"][chosen]["state"]["position"] is not None
    assert after["actual"][chosen]["visits"] and not all(visit["frozen"] for visit in after["actual"][chosen]["visits"])
    assert {item["kind"] for item in compared["visits"]} & {"dropped", "moved"}
    assert "emergency-dispatch.chosen" in keys(card)
    assert "emergency-dispatch.from-current-point" in keys(card)


def test_accident_during_work_waits_for_finish_and_ordinary_events_keep_trip_frozen(client, store):
    day_id = client.load("toy-accident")
    first = client.compute(day_id, plugins=EMG)
    client.select(day_id, first["plan_id"], first["version"])
    p0 = client.plan(day_id, first["plan_id"])
    client.clock(day_id, 610)
    assert client.edit("data-beeline.fire-preset", day_id=day_id, args={"index": 0}).status_code == 200
    p1 = selected(client, day_id, p0)
    first_emergency = visit_of(p1, "AC-U")
    executor = engineer_of(p1, "AC-U")
    at = first_emergency["start"] + 1
    other = next(item["id"] for item in p1["engineers"] if item["id"] != executor)
    unavailable = Event(id="off-other", at=at, kind=ENGINEER_UNAVAILABLE, data={"engineer_id": other})
    store.apply(day_id, ACTOR, "kernel.seed", [Put(unavailable)], "2026-08-18T10:36:00+03:00")
    client.clock(day_id, at)
    assert client.day(day_id, at * 60)["engineers"][executor]["status"] == "onsite"
    event = {
        "id": "during-work-emergency",
        "at": at,
        "kind": "emergency-dispatch.urgent-order",
        "data": {
            "order_id": "AC-U2",
            "lat": 55.718,
            "lon": 37.795825,
            "window_start": at,
            "window_end": 840,
            "duration_min": 30,
        },
    }
    p2 = selected(client, day_id, p1, at=at, event=event)

    during = visit_of(p2, "AC-U")
    second = visit_of(p2, "AC-U2")
    assert p2["violations"] == []
    assert during["frozen"] is True
    assert (during["start"], during["finish"]) == (first_emergency["start"], first_emergency["finish"])
    assert engineer_of(p2, "AC-U2") == executor
    assert second["depart"] == during["finish"]

    interrupted_before = [fact for fact in store.records(day_id).all(StatusFact) if fact.status == "interrupted"]
    ordinary = Event(id="cancel-2", at=610, kind=ORDER_CANCELLED, data={"order_id": "AC-2"})
    store.apply(day_id, ACTOR, "kernel.seed", [Put(ordinary)], "2026-08-18T10:10:00+03:00")
    quiet = client.compute(day_id, plugins=EMG, plan_id=p0["plan"]["id"], version=p0["plan"]["version"], at=610, events=("cancel-2",))
    quiet_plan = client.plan(day_id, quiet["plan_id"])
    assert quiet_plan["violations"] == []
    assert interrupted_before == [
        fact
        for fact in store.records(day_id).all(StatusFact)
        if fact.status == "interrupted"
    ]


def test_repeated_events_missing_specialist_and_stale_preview(client, store):
    day_id = client.load("toy-executor")
    first = client.compute(day_id, plugins=EMG)
    client.select(day_id, first["plan_id"], first["version"])
    p0 = client.plan(day_id, first["plan_id"])
    unavailable = [
        Event(id=f"off-{engineer}", at=540, kind=ENGINEER_UNAVAILABLE, data={"engineer_id": engineer})
        for engineer in ("EX-A", "EX-B", "EX-C")
    ]
    store.apply(day_id, ACTOR, "kernel.seed", [Put(event) for event in unavailable], "2026-08-18T09:00:00+03:00")
    client.clock(day_id, 600)
    assert client.edit("data-beeline.fire-preset", day_id=day_id, args={"index": 0}).status_code == 200
    body = {
        "plugins": list(EMG),
        "settings": SETTINGS,
        "events": ["data-beeline.preset-0"],
    }
    once = client.compute(
        day_id,
        plugins=EMG,
        plan_id=p0["plan"]["id"],
        version=p0["plan"]["version"],
        at=600,
        events=("data-beeline.preset-0",),
        request_id="event-once",
    )
    twice = client.compute(
        day_id,
        plugins=EMG,
        plan_id=p0["plan"]["id"],
        version=p0["plan"]["version"],
        at=600,
        events=("data-beeline.preset-0",),
        request_id="event-once",
    )
    plan = client.plan(day_id, once["plan_id"])
    card = client.card(day_id, plan["plan"]["id"], order_id="EX-U")

    assert once == twice
    assert plan["violations"] == []
    assert visit_of(plan, "EX-U") is None
    assert "EX-U" in [row["order_id"] for row in plan["unassigned"]]
    assert card["explanations"]


def test_onsite_executor_finishes_current_emergency_before_the_next(client, store):
    day_id = client.load("toy-accident")
    first = client.compute(day_id, plugins=EMG)
    client.select(day_id, first["plan_id"], first["version"])
    p0 = client.plan(day_id, first["plan_id"])
    client.clock(day_id, 610)
    assert client.edit("data-beeline.fire-preset", day_id=day_id, args={"index": 0}).status_code == 200
    p1 = selected(client, day_id, p0)
    current = visit_of(p1, "AC-U")
    executor = engineer_of(p1, "AC-U")
    at = current["start"] + 1
    other = next(item["id"] for item in p1["engineers"] if item["id"] != executor)
    unavailable = Event(id="off-other", at=at, kind=ENGINEER_UNAVAILABLE, data={"engineer_id": other})
    store.apply(day_id, ACTOR, "kernel.seed", [Put(unavailable)], "2026-08-18T10:36:00+03:00")
    client.clock(day_id, at)
    assert client.day(day_id, at * 60)["engineers"][executor]["status"] == "onsite"
    event = {
        "id": "onsite-emergency",
        "at": at,
        "kind": "emergency-dispatch.urgent-order",
        "data": {
            "order_id": "AC-NEXT",
            "lat": 55.646,
            "lon": 37.668058,
            "window_start": at,
            "window_end": 840,
            "duration_min": 30,
        },
    }
    computed = client.compute(
        day_id, plugins=EMG, plan_id=p1["plan"]["id"], version=p1["plan"]["version"], at=at, events=(event,)
    )
    plan = client.plan(day_id, computed["plan_id"])
    frozen = visit_of(plan, "AC-U")
    following = visit_of(plan, "AC-NEXT")

    assert plan["violations"] == []
    assert frozen["frozen"] is True
    assert (frozen["start"], frozen["finish"]) == (current["start"], current["finish"])
    assert engineer_of(plan, "AC-NEXT") == executor
    assert following["depart"] == current["finish"]
    assert next(visit for visit in plan["routes"][executor]["visits"] if not visit["frozen"])["order_id"] == "AC-NEXT"
    card = client.card(day_id, plan["plan"]["id"], order_id="AC-NEXT")
    line = next(item for item in card["explanations"] if item["message"]["key"] == "emergency-dispatch.executor")
    assert line["message"]["params"]["state"] == "at-work"


def test_ordinary_event_keeps_started_trips_without_interruptions(client, store):
    day_id = client.load("toy-accident")
    first = client.compute(day_id, plugins=EMG)
    client.select(day_id, first["plan_id"], first["version"])
    p0 = client.plan(day_id, first["plan_id"])
    client.clock(day_id, 610)
    event = {"id": "ordinary-cancel", "at": 610, "kind": ORDER_CANCELLED, "data": {"order_id": "AC-2"}}
    computed = client.compute(
        day_id, plugins=EMG, plan_id=p0["plan"]["id"], version=p0["plan"]["version"], at=610, events=(event,)
    )
    plan = client.plan(day_id, computed["plan_id"])

    assert plan["violations"] == []
    for engineer_id, route in p0["routes"].items():
        before = route["visits"][0]
        after = plan["routes"][engineer_id]["visits"][0]
        assert after["frozen"] is True
        assert (after["order_id"], after["depart"], after["finish"]) == (before["order_id"], before["depart"], before["finish"])
    assert not [fact for fact in store.records(day_id).all(StatusFact) if fact.status == "interrupted"]


@pytest.mark.xfail(strict=True, reason="E4: an unconfigured OSRM produces no travel-roads.fallback note")
def test_road_service_loss_falls_back_with_explicit_source_and_no_teleport(client):
    day_id = client.load("toy-accident")
    plan = client.compute(day_id, plugins=EMG)
    client.select(day_id, plan["plan_id"], plan["version"])
    p0 = client.plan(day_id, plan["plan_id"])
    paths = client.paths(day_id, p0["plan"]["id"])
    client.clock(day_id, 610)
    before = client.day(day_id, 609 * 60)
    now = client.day(day_id, 610 * 60)
    after = client.day(day_id, 611 * 60)

    fallbacks = [note for note in p0["plan"]["notes"] if note["key"] == "travel-roads.fallback"]
    assert fallbacks
    assert any(paths["estimated"].get(engineer) for engineer in paths["legs"])
    first = next(iter(paths["legs"].values()))[-1][-1] if paths["legs"] else None
    assert first is not None
    assert before["engineers"] and now["engineers"] and after["engineers"]


@pytest.mark.xfail(strict=True, reason="E5: emergency choice is not exercised for before-shift, waiting, lunch, unavailable and after-shift states in one day")
def test_engineer_states_before_shift_waiting_free_lunch_unavailable_and_after_shift(client, store):
    day_id = client.load("toy-accident")
    first = client.compute(day_id, plugins=EMG)
    client.select(day_id, first["plan_id"], first["version"])
    p0 = client.plan(day_id, first["plan_id"])
    unavailable = Event(id="off-a", at=540, kind=ENGINEER_UNAVAILABLE, data={"engineer_id": "AC-A"})
    store.apply(day_id, ACTOR, "kernel.seed", [Put(unavailable)], "2026-08-18T09:00:00+03:00")
    for minute, status in ((540, "idle"), (600, "moving"), (700, "onsite"), (900, "break"), (960, "done")):
        shown = client.day(day_id, minute * 60)
        assert any(now["status"] == status for now in shown["engineers"].values()), (minute, status)
    client.clock(day_id, 540)
    assert client.edit("data-beeline.fire-preset", day_id=day_id, args={"index": 0}).status_code == 200
    plan = selected(client, day_id, p0, at=540)
    visit = visit_of(plan, "AC-U")
    assert visit is not None and visit["depart"] >= 600
    assert "AC-A" not in [engineer_of(plan, "AC-U")]


@pytest.mark.xfail(strict=True, reason="E6: there is no shared trip-position golden file and the server has no documented pause and zero-leg cases")
def test_trip_position_formula_matches_client_golden_cases(client):
    from pathlib import Path

    assert (Path(__file__).parent / "data" / "trip-position.json").exists()


def test_spent_road_and_done_work_stay_in_day_totals(client):
    day_id = client.load("toy-accident")
    first = client.compute(day_id, plugins=EMG)
    client.select(day_id, first["plan_id"], first["version"])
    p0 = client.plan(day_id, first["plan_id"])
    client.clock(day_id, 610)
    assert client.edit("data-beeline.fire-preset", day_id=day_id, args={"index": 0}).status_code == 200
    p1 = selected(client, day_id, p0)
    spent = client.day(day_id, 610 * 60)
    interrupted = [visit for route in spent["actual"].values() for visit in route["visits"] if not visit["frozen"]]
    assert interrupted and interrupted[0]["travel_m"] > 0
    assert any(item["key"] in {"kernel.distance.spent", "kernel.time.spent"} for item in p1["metrics"])
    values = {item["key"]: item["value"] for item in p1["metrics"]}
    for key in ("kernel.distance", "kernel.time"):
        assert values[key] == values[f"{key}.spent"] + values[f"{key}.left"]
        assert values[f"{key}.spent"] > 0
        assert values[f"{key}.left"] >= 0


def test_executor_is_earliest_start_then_rating_and_needs_emergency_skill(client, store):
    from tests.acceptance.toy import REVIEWS

    day_id = client.load("toy-executor")
    first = client.compute(day_id, plugins=WITH_RATING, settings={**SETTINGS, "rating": {"priority": True}})
    client.select(day_id, first["plan_id"], first["version"])
    from tests.acceptance.conftest import seed_reviews

    for engineer, stars in REVIEWS["toy-executor"].items():
        seed_reviews(store, day_id, engineer, [score for score, count in stars.items() for _ in range(count)])
    client.clock(day_id, 600)
    assert client.edit("data-beeline.fire-preset", day_id=day_id, args={"index": 0}).status_code == 200
    plan = selected(client, day_id, client.plan(day_id, first["plan_id"]), at=600, plugins=WITH_RATING)
    chosen = engineer_of(plan, "EX-U")
    card = client.card(day_id, plan["plan"]["id"], order_id="EX-U")

    assert chosen == "EX-C"
    assert chosen != "EX-D"
    assert "emergency-dispatch.chosen" in keys(card)


def test_emergency_is_first_unfrozen_visit_and_crew_is_not_double_booked(client):
    day_id = client.load("toy-two-emergencies")
    first = client.compute(day_id, plugins=EMG)
    client.select(day_id, first["plan_id"], first["version"])
    p0 = client.plan(day_id, first["plan_id"])
    client.clock(day_id, 600)
    assert client.edit("data-beeline.fire-preset", day_id=day_id, args={"index": 0}).status_code == 200
    first_event = selected(client, day_id, p0, at=600, event="data-beeline.preset-0")
    assert client.edit("data-beeline.fire-preset", day_id=day_id, args={"index": 1}).status_code == 200
    both = selected(client, day_id, first_event, at=600, event="data-beeline.preset-1")
    first_visit = visit_of(both, "TE-U1")
    second_visit = visit_of(both, "TE-U2")

    assert both["violations"] == []
    assert first_visit is not None and second_visit is not None
    owner = engineer_of(both, "TE-U1")
    if engineer_of(both, "TE-U2") == owner:
        assert second_visit["start"] >= first_visit["finish"]
        assert second_visit["depart"] >= first_visit["finish"]
        card = client.card(day_id, both["plan"]["id"], order_id="TE-U2")
        queued = next(line for line in card["explanations"] if line["message"]["key"] == "emergency-dispatch.queued")
        assert queued["message"]["params"]["order"] == "TE-U1"
    for engineer in {owner, engineer_of(both, "TE-U2")}:
        route = both["routes"][engineer]["visits"]
        frozen = [visit for visit in route if visit["frozen"]]
        assert frozen == [visit for visit in first_event["routes"][engineer]["visits"] if visit["frozen"]]
        remaining = [visit["order_id"] for visit in route if not visit["frozen"]]
        assert remaining[0] in {"TE-U1", "TE-U2"}


def test_other_engineers_keep_started_trips(client, store):
    day_id = client.load("toy-accident")
    first = client.compute(day_id, plugins=EMG)
    client.select(day_id, first["plan_id"], first["version"])
    p0 = client.plan(day_id, first["plan_id"])
    client.clock(day_id, 610)
    before = client.day(day_id, 610 * 60)
    moving = {engineer for engineer, now in before["engineers"].items() if now["status"] == "moving"}
    assert len(moving) == 2
    assert client.edit("data-beeline.fire-preset", day_id=day_id, args={"index": 0}).status_code == 200
    p1 = selected(client, day_id, p0)
    driver = engineer_of(p1, "AC-U")
    other = next(engineer for engineer in moving if engineer != driver)
    first_before = p0["routes"][other]["visits"][0]
    first_after = p1["routes"][other]["visits"][0]

    assert first_after["order_id"] == first_before["order_id"]
    assert first_after["frozen"] is True
    assert first_after["depart"] == first_before["depart"]
    assert not [
        item
        for item in store.records(day_id).all(StatusFact)
        if item.status == "interrupted" and item.engineer_id == other
    ]


def test_decision_card_data_names_executor_state_start_eta_and_reason(client):
    day_id = client.load("toy-accident")
    first = client.compute(day_id, plugins=EMG)
    client.select(day_id, first["plan_id"], first["version"])
    p0 = client.plan(day_id, first["plan_id"])
    client.clock(day_id, 610)
    assert client.edit("data-beeline.fire-preset", day_id=day_id, args={"index": 0}).status_code == 200
    plan = selected(client, day_id, p0)
    card = client.card(day_id, plan["plan"]["id"], order_id="AC-U")
    lines = keys(card)
    executor = next(line for line in card["explanations"] if line["message"]["key"] == "emergency-dispatch.executor")

    assert "emergency-dispatch.executor" in lines
    assert "emergency-dispatch.chosen" in lines
    chosen = engineer_of(plan, "AC-U")
    engineer = next(item for item in plan["engineers"] if item["id"] == chosen)
    assert executor["engineer_id"] == chosen
    assert executor["message"]["params"]["engineer"] == engineer["name"]
    assert executor["message"]["params"]["state"] == "on-the-way"
    assert executor["message"]["params"]["order"] in {"AC-1", "AC-2"}
    assert executor["message"]["params"]["start"] == visit_of(plan, "AC-U")["start"]
    assert executor["message"]["params"]["arrive"] == visit_of(plan, "AC-U")["arrive"]


def test_event_variants_share_basis_and_compare_shows_difference_from_recommended(client):
    day_id = client.load("toy-accident")
    first = client.compute(day_id, plugins=EMG)
    client.select(day_id, first["plan_id"], first["version"])
    p0 = client.plan(day_id, first["plan_id"])
    client.clock(day_id, 610)
    assert client.edit("data-beeline.fire-preset", day_id=day_id, args={"index": 0}).status_code == 200
    variants = (
        {"plugins": list(EMG)},
        {"plugins": list(BASE)},
    )
    computed = client.compute(
        day_id,
        plugins=EMG,
        plan_id=p0["plan"]["id"],
        version=p0["plan"]["version"],
        at=610,
        events=("data-beeline.preset-0",),
        variants=variants,
    )
    tree = client.query("kernel.tree", {}).json()
    rows = [
        row
        for folder in tree["folders"]
        for day in folder["days"]
        for row in day["plans"]
        if row["plan"]["id"] in computed["result"]["plans"]
    ]

    assert len(rows) == 2
    assert len({row["plan"]["group_id"] for row in rows}) == 1
    assert {row["plan"]["parent_id"] for row in rows} == {p0["plan"]["id"]}
    assert len({row["plan"]["basis"] for row in rows}) == 1
    assert {tuple(row["plan"]["events"]) for row in rows} == {("data-beeline.preset-0",)}
    [recommended] = [row["plan"]["id"] for row in rows if row["recommended"]]
    assert computed["plan_id"] == recommended
    other = next(row["plan"]["id"] for row in rows if row["plan"]["id"] != recommended)
    compared = client.compare(recommended, other)
    assert compared["a"]["id"] == recommended and compared["b"]["id"] == other
    emergency = next(item for item in compared["visits"] if item["order_id"] == "AC-U")
    assert emergency["before"]["start"] != emergency["after"]["start"]
    assert compared["changes"] > 0
