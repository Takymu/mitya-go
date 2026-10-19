"""Хуки событий на виде в памяти: заявка из события, разворот выехавшего инженера, отметка на пути, живая авария."""

import pytest
from planner.kernel.api import Moment, StartPoint
from planner.kernel.changes import Block
from planner.kernel.evaluation import Evaluation
from planner.kernel.messages import message
from planner.kernel.records import (
    ORDER_ADDED,
    DayState,
    Engineer,
    EngineerState,
    Event,
    Order,
    Point,
    PositionFact,
    Route,
    StatusFact,
    Visit,
)
from planner.plugins.emergency_dispatch import (
    Dispatch,
    check_event,
    choose_executor,
    explain,
)
from planner.plugins.emergency_dispatch.order import URGENT_ORDER

from tests.kernel.fakes import FakeView

DEPOT = Point(55.75, 37.60)
O1 = Order(id="o1", point=Point(55.76, 37.60))
SOS = Order(id="SOS", point=DEPOT, fields={"priority": "urgent"})
EARLIER = Order(id="SOS0", point=Point(55.77, 37.60), fields={"priority": "urgent", "reported_live": True})
E1 = Engineer(id="e1", name="Иванов", mode="car")
TO_O1 = Visit("o1", depart=540, arrive=543, start=543, finish=573, travel_min=3, travel_m=1112)
TO_EARLIER = Visit("SOS0", depart=540, arrive=545, start=545, finish=575, travel_min=5, travel_m=2224)
ADDED = Event(id="sos", at=541, kind=ORDER_ADDED, data={"order_id": SOS.id})


def straight(mode, points):
    return (((points[0].lat, points[0].lon), (points[1].lat, points[1].lon)),)


def view_at(at, done=(TO_O1,), records=(), break_span=None):
    """Вид в минуту at: e1 едет к последнему визиту done; оценка кладёт аварию e1 через минуту и помнит черновик."""
    state = EngineerState("e1", free_at=done[-1].finish, position=O1.point, done=done, break_span=break_span)
    day = DayState(day_id="d1", at=at, basis=0, pool=(SOS.id,), engineers={"e1": state}, at_s=at * 60)
    asked = []

    def evaluate(routes, changes, only):
        asked.append((dict(routes), tuple(change.record for change in changes)))
        visit = Visit(routes["e1"][-1], at, at + 1, at + 1, at + 31, 1, 370)
        return Evaluation(routes={"e1": Route("e1", visits=(visit,))})

    services = {"evaluate": evaluate, "start_point": lambda engineer: StartPoint(DEPOT), "path": straight}
    return FakeView(records=(E1, O1, SOS, ADDED, *records), day=day, services=services), asked


def routes_of(asked):
    return [routes for routes, _ in asked]


def answer_of(view, event=ADDED):
    return [change.record for change in choose_executor(Moment("after:event", event=event), view) or ()]


@pytest.mark.parametrize(("at", "break_span"), [(541, None), (542, (541, 571))], ids=["driving", "after-a-break"])
def test_an_engineer_on_the_way_is_stopped_where_he_has_got_to(at, break_span):
    view, asked = view_at(at, break_span=break_span)

    records = answer_of(view)
    mark = next(record for record in records if isinstance(record, PositionFact))

    assert asked == [({"e1": (SOS.id,)}, tuple(records[:-1]))]
    assert StatusFact("e1", "o1", "interrupted", at * 60, "emergency-dispatch") in records
    assert (mark.at_s, mark.point.lon) == (at * 60, 37.60)
    assert mark.point.lat == pytest.approx(55.75 + 0.01 / 3)
    assert Dispatch(SOS.id, "e1", 541, released="o1") in records


def test_the_computed_point_does_not_replace_a_phone_mark_of_the_same_second():
    view, _ = view_at(541)

    mark = next(record for record in answer_of(view) if isinstance(record, PositionFact))

    assert mark.id != PositionFact("e1", 541 * 60, Point(55.76, 37.60), source="phone").id


def test_a_tracker_mark_since_departure_is_kept_instead_of_a_computed_point():
    tracker = PositionFact("e1", 540 * 60 + 30, Point(55.7531, 37.60), source="tracker")
    view, _ = view_at(541, records=(tracker,))

    records = answer_of(view)

    assert [record for record in records if isinstance(record, PositionFact)] == []
    assert StatusFact("e1", "o1", "interrupted", 541 * 60, "emergency-dispatch") in records


def test_an_emergency_later_than_the_minute_of_the_calculation_writes_no_facts_before_the_call():
    view, asked = view_at(541)
    later = Event(id="sos", at=600, kind=ORDER_ADDED, data={"order_id": SOS.id})

    records = answer_of(view, later)

    assert routes_of(asked) == [{"e1": ("o1", SOS.id)}]
    assert [record for record in records if isinstance(record, (StatusFact, PositionFact))] == []
    assert Dispatch(SOS.id, "e1", 600) in records


def test_an_engineer_on_the_way_to_a_live_emergency_is_not_turned_around():
    view, asked = view_at(541, done=(TO_EARLIER,), records=(EARLIER,))

    records = answer_of(view)

    assert routes_of(asked) == [{"e1": (EARLIER.id, SOS.id)}]
    assert [record for record in records if isinstance(record, (StatusFact, PositionFact))] == []
    assert Dispatch(SOS.id, "e1", 541) in records


REPORTED = {"lat": 55.751, "lon": 37.601, "address": "ул. Тестовая, 1", "window_start": 540, "window_end": 1200}


def test_an_emergency_reported_without_an_order_gets_its_order_from_the_event():
    view, asked = view_at(541)
    event = Event(id="call", at=541, kind=URGENT_ORDER, data={**REPORTED, "duration_min": 60})

    records = answer_of(view, event)

    assert Order(
        id="SOS-003",
        point=Point(55.751, 37.601, "ул. Тестовая, 1"),
        fields={
            "address": "ул. Тестовая, 1",
            "district": "",
            "skill": "emergency",
            "work_type": "Глобальная проблема",
            "hd_type": "Авария",
            "duration_min": 60,
            "window_start": 540,
            "window_end": 1200,
            "priority": "urgent",
            "geocode_quality": "manual",
            "event_id": "call",
            "reported_live": True,
            "reported_at": 541,
        },
    ) in records
    assert routes_of(asked) == [{"e1": ("SOS-003",)}]
    assert Dispatch("SOS-003", "e1", 541, released="o1") in records


@pytest.mark.parametrize(
    ("data", "at", "reason"),
    [
        ({**REPORTED, "lat": None, "duration_min": 60}, 541, message("emergency-dispatch", "bad-event")),
        ({**REPORTED, "window_start": 1300, "duration_min": 60}, 541, message("emergency-dispatch", "bad-event")),
        ({**REPORTED, "duration_min": 60}, 1201, message("emergency-dispatch", "window-closed", end=1200, at=1201)),
        ({**REPORTED, "duration_min": 60, "order_id": "o1"}, 541, message("emergency-dispatch", "order-exists", order="o1")),
        ({**REPORTED, "duration_min": 60, "order_id": "o1\n"}, 541, message("emergency-dispatch", "bad-event")),
        ({**REPORTED, "duration_min": 60, "order_id": "S" * 121}, 541, message("emergency-dispatch", "bad-event")),
        ({**REPORTED, "duration_min": 60, "address": "x" * 1001}, 541, message("emergency-dispatch", "bad-event")),
    ],
    ids=["no-point", "window-backwards", "window-closed", "order-exists", "id-space", "id-long", "address-long"],
)
def test_an_emergency_event_the_order_cannot_come_from_is_refused(data, at, reason):
    view, _ = view_at(541)

    refused = check_event(Moment("before:event", event=Event(id="call", at=at, kind=URGENT_ORDER, data=data)), view)

    assert refused == Block(reason)


def test_an_ordinary_new_order_is_left_to_the_common_calculation():
    view, asked = view_at(541, records=(Order(id="o9", point=DEPOT),))

    assert choose_executor(Moment("after:event", event=Event("o9", 541, ORDER_ADDED, {"order_id": "o9"})), view) is None
    assert asked == []


def test_the_card_of_a_turned_around_engineer_names_the_interrupted_order_until_he_leaves():
    view = FakeView(records=(SOS, ADDED, Dispatch(SOS.id, "e1", 541, released="o1")))
    waiting = Visit(SOS.id, depart=541, arrive=542, start=542, finish=572)
    planned = Evaluation(routes={"e1": Route("e1", visits=(waiting,))})
    left = Evaluation(routes={"e1": Route("e1", visits=(Visit(SOS.id, 541, 542, 542, 572, frozen=True),))})

    lines = [(line.message, line.order_id, line.engineer_id) for line in explain(planned, view)]

    assert lines == [
        (message("emergency-dispatch", "chosen"), SOS.id, "e1"),
        (message("emergency-dispatch", "from-current-point", order="o1"), SOS.id, "e1"),
    ]
    assert list(explain(left, view)) == []
