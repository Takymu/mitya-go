"""Плагин field-http: пакет фактов с телефона командой и отметки трекера через intake, проверка и повторы."""

import json

import pytest
from planner.kernel.changes import Actor, Block, CommandCall, Committed, Reply
from planner.kernel.messages import message
from planner.kernel.records import (
    Day,
    Engineer,
    Order,
    Plan,
    Point,
    PositionFact,
    StatusFact,
    Vehicle,
)
from planner.kernel.runtime import commands
from planner.kernel.runtime.commands import Rejected
from planner.plugins.field_http.intake import push, tracker

from tests.kernel.fakes import FakeView, empty_day
from tests.plugins.field_sim.kernel import (
    DAY,
    DISPATCHER,
    SOLVING,
    make_runtime,
    selected_plan,
)

PHONE = {"type": "position", "engineer_id": "e1", "at_s": 36000, "lat": 55.75, "lon": 37.6}
ARRIVED = {"type": "status", "engineer_id": "e1", "order_id": "o1", "status": "arrived", "at_s": 36060}
RECORDS = (
    Day("d1", "2026-10-19", fields={"timezone": "Europe/Moscow"}),
    Engineer("e1", "Иванов", "car", vehicle_id="v1"),
    Engineer("e2", "Петров", "car", vehicle_id="v1"),
    Engineer("e3", "Сидоров", "foot"),
    Vehicle("v1", "car"),
    Order("o1", Point(55.76, 37.60)),
)


def device(engineer_id):
    return Actor(kind="device", id=f"{engineer_id}-tracker", subject=engineer_id)


PHONE_OF_E3 = device("e3")


def field_view(*records, settings=None, actor=PHONE_OF_E3):
    return FakeView(
        records=(*RECORDS, *records), day=empty_day("d1"), settings=settings or {"max_batch": 1000}, actor=actor
    )


def facts(answer):
    return [change.record for change in answer.changes]


def test_a_phone_batch_becomes_facts_with_the_push_source():
    answer = push({"events": [PHONE, ARRIVED]}, field_view())

    assert isinstance(answer, Reply) and answer.result == {"accepted": 2, "duplicates": 0}
    assert facts(answer) == [
        PositionFact("e1", 36000, Point(55.75, 37.6), "person", "field-http.push"),
        StatusFact("e1", "o1", "arrived", 36060, "field-http.push"),
    ]


def test_repeats_inside_the_batch_and_facts_already_in_the_day_are_duplicates():
    known = StatusFact("e1", "o1", "arrived", 36060, "field-http.push")

    answer = push({"events": [PHONE, PHONE, ARRIVED, {**PHONE, "carrier": "car"}]}, field_view(known))

    assert answer.result == {"accepted": 2, "duplicates": 2}
    assert [fact.id for fact in facts(answer)] == ["e1:person:36000", "e1:car:36000"]


@pytest.mark.parametrize(
    ("event", "reason"),
    [
        ({**PHONE, "engineer_id": "e9"}, message("field-http", "unknown-engineer", engineer="e9")),
        ({**ARRIVED, "order_id": "o9"}, message("field-http", "unknown-order", order="o9")),
        ({**ARRIVED, "status": "lunch"}, message("field-http", "bad-status", status="lunch")),
        ({**PHONE, "lat": "north"}, message("field-http", "bad-event", number=2)),
        ({**PHONE, "carrier": "bike"}, message("field-http", "bad-event", number=2)),
        ({**PHONE, "lat": float("nan")}, message("field-http", "bad-event", number=2)),
        ({**PHONE, "lon": float("inf")}, message("field-http", "bad-event", number=2)),
    ],
)
def test_one_unknown_or_broken_event_refuses_the_whole_batch(event, reason):
    assert push({"events": [ARRIVED, event]}, field_view()) == Block(reason)


def test_a_batch_over_the_limit_or_without_a_list_is_refused():
    assert push({"events": [PHONE] * 3}, field_view(settings={"max_batch": 2})) == Block(
        message("field-http", "batch-too-large", max=2)
    )
    assert push({"events": "PHONE"}, field_view()) == Block(message("field-http", "bad-batch"))


def body(device, *times):
    return json.dumps({"device": device, "points": [{"time": at, "lat": 55.75, "lon": 37.6} for at in times]}).encode()


def test_a_car_tracker_marks_every_engineer_of_the_car_in_day_seconds():
    sent = body("v1", "2026-10-19T10:00:00+03:00", "2026-10-19T07:00:30Z", "2026-10-19T10:01:00")

    answer = tracker(sent, {}, field_view(actor=device("e2")))

    assert answer.result == {"accepted": 6, "duplicates": 0, "outside": 0}
    assert {(fact.engineer_id, fact.carrier, fact.at_s) for fact in facts(answer)} == {
        (engineer, "car", at_s) for engineer in ("e1", "e2") for at_s in (36000, 36030, 36060)
    }
    assert {fact.source for fact in facts(answer)} == {"field-http.tracker"}


def test_a_phone_tracker_marks_its_engineer_from_epoch_seconds():
    answer = tracker(body("e3", 1792393200), {}, field_view())

    assert [(fact.engineer_id, fact.carrier, fact.at_s) for fact in facts(answer)] == [("e3", "person", 36000)]


@pytest.mark.parametrize(
    ("sent", "reason"),
    [
        (body("x9", 1792393200), message("field-http", "unknown-device", device="x9")),
        (body("e3", "at ten"), message("field-http", "bad-time", value="at ten")),
        (b"{not json", message("field-http", "bad-batch")),
        (b'{"device":"e3","points":[{"time":NaN,"lat":55.7,"lon":37.6}]}', message("field-http", "bad-batch")),
        (b'{"device":"e3","points":[{"time":1792393200,"lat":NaN,"lon":37.6}]}', message("field-http", "bad-batch")),
        (b'{"device":"e3","points":[{"time":0,"lat":55.7,"lon":-Infinity}]}', message("field-http", "bad-batch")),
    ],
)
def test_a_tracker_body_with_an_unknown_device_or_time_is_refused(sent, reason):
    assert tracker(sent, {}, field_view()) == Block(reason)


def test_a_tracker_body_with_extra_fields_and_a_numeric_device_id_is_read():
    imei = Engineer("e4", "Козлов", "car", vehicle_id="356938035643809")
    sent = b'{"device":356938035643809,"battery":80,"points":[{"time":1792393200,"lat":55.7,"lon":37.6,"speed":42}]}'

    answer = tracker(sent, {}, field_view(imei, actor=device("e4")))

    assert [(fact.engineer_id, fact.carrier, fact.at_s) for fact in facts(answer)] == [("e4", "car", 36000)]


def test_tracker_points_of_another_day_are_counted_and_the_points_of_this_day_go_in():
    sent = body("e3", "2026-10-18T19:00:00+03:00", "2026-10-19T08:00:00+03:00", "2026-10-20T00:00:05+03:00")

    answer = tracker(sent, {}, field_view())

    assert answer.result == {"accepted": 1, "duplicates": 0, "outside": 2}
    assert [fact.at_s for fact in facts(answer)] == [28800]


@pytest.mark.parametrize(
    ("actor", "sent"),
    [
        (Actor(kind="session", id=""), "e3"),
        (Actor(kind="session", id="s1"), "v1"),
        (device("e3"), "v1"),
        (device("e1"), "e3"),
    ],
)
def test_a_tracker_body_from_someone_other_than_the_device_is_refused(actor, sent):
    assert tracker(body(sent, 1792393200), {}, field_view(actor=actor)) == Block(
        message("field-http", "foreign-device", device=sent)
    )


def test_a_day_in_an_unknown_time_zone_refuses_tracker_times():
    view = FakeView(
        records=(Day("d1", "2026-10-19", fields={"timezone": "Mars/Base"}), *RECORDS[1:]),
        day=empty_day("d1"),
        actor=device("e3"),
    )

    assert tracker(body("e3", 1792393200), {}, view) == Block(message("field-http", "bad-timezone", zone="Mars/Base"))


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    return make_runtime(tmp_path, monkeypatch, (*SOLVING, "field-http"))


def phone_call(request_id, *events):
    return CommandCall(name="field-http.push", day_id=DAY.id, request_id=request_id, args={"events": list(events)})


def test_a_phone_batch_goes_into_the_day_through_a_command_and_a_repeat_adds_nothing(runtime):
    status = {**ARRIVED, "order_id": "o1"}

    first = commands.execute(runtime, phone_call("r1", PHONE, status), DISPATCHER)
    again = commands.execute(runtime, phone_call("r2", PHONE, status), DISPATCHER)

    assert isinstance(first, Committed) and first.result == {"accepted": 2, "duplicates": 0}
    assert again.result == {"accepted": 0, "duplicates": 2}
    records = runtime.store.records(DAY.id)
    assert [fact.id for fact in records.all(StatusFact)] == ["e1:o1:arrived:36060"]
    assert [fact.id for fact in records.all(PositionFact)] == ["e1:person:36000"]


def test_a_phone_batch_sent_with_a_plan_leaves_the_plan_alone(runtime):
    plan = selected_plan(runtime)
    call = phone_call("r1", PHONE).model_copy(update={"plan_id": plan.id, "expected_version": plan.version})

    refused = commands.execute(runtime, call, DISPATCHER)

    assert refused == Rejected(reasons=(message("field-http", "plan-bound"),))
    assert runtime.store.records(DAY.id).get(Plan, plan.id).version == plan.version


def test_the_kernel_checks_fact_ranges_for_the_plugin(runtime):
    refused = commands.execute(runtime, phone_call("r1", {**PHONE, "lat": 95.0}), DISPATCHER)

    assert isinstance(refused, Rejected)
    assert refused.reasons == (message("kernel", "fact.range", field="latitude", value=95.0),)


def test_a_tracker_body_comes_in_through_the_kernel_intake(runtime):
    sent = body("e2", "2026-10-19T10:00:00+03:00")

    committed = commands.intake(runtime, "field-http.tracker", sent, {"content-type": "application/json"}, device("e2"))

    assert isinstance(committed, Committed) and committed.result == {"accepted": 1, "duplicates": 0, "outside": 0}
    assert [fact.id for fact in runtime.store.records(DAY.id).all(PositionFact)] == ["e2:person:36000"]


def test_an_anonymous_tracker_body_writes_nothing_into_the_day(runtime):
    sent = body("e2", "2026-10-19T10:00:00+03:00")

    refused = commands.intake(runtime, "field-http.tracker", sent, {}, Actor(kind="session", id=""))

    assert refused == Rejected(reasons=(message("field-http", "foreign-device", device="e2"),))
    assert list(runtime.store.records(DAY.id).all(PositionFact)) == []
