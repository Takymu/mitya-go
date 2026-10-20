"""Хуки событий на виде в памяти: заявка из события, разворот выехавшего инженера, отметка на пути, живая авария."""

import sys
from dataclasses import replace
from functools import cache

import pytest
from planner.kernel.api import Moment, Nodes, Query, StartPoint, query_spec
from planner.kernel.changes import Block
from planner.kernel.evaluation import Evaluation, Violation
from planner.kernel.messages import message
from planner.kernel.records import (
    ORDER_ADDED,
    DayState,
    Engineer,
    EngineerState,
    Event,
    Order,
    Plan,
    Point,
    PositionFact,
    Route,
    StatusFact,
    Visit,
)
from planner.kernel.runtime import loader
from planner.kernel.runtime.store import open_store
from planner.kernel.settings import VariantParams
from planner.kernel.terms import FirstVisit
from planner.paths import DATA_DIR
from planner.plugins import emergency_dispatch, engine_ortools, rating, start_office
from planner.plugins.emergency_dispatch import (
    Dispatch,
    Unserved,
    check_event,
    choose_executor,
    explain,
    first_visit,
    seed,
)
from planner.plugins.emergency_dispatch.dispatch import earliest, refusal
from planner.plugins.emergency_dispatch.order import URGENT_ORDER

from tests.acceptance.toy import REVIEWS
from tests.kernel.fakes import FakeView
from tests.kernel.runtime.test_end_to_end import module
from tests.plugins.emergency_dispatch.test_end_to_end import fire, select_first_plan, toy_day
from tests.plugins.rating.test_rating import Review, ReviewsArgs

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


def view_at(at, done=(TO_O1,), records=(), break_span=None, violations=(), closed=False, plan=None):
    """Вид в минуту at: e1 едет к последнему визиту done; оценка кладёт аварию e1 через минуту и помнит черновик."""
    state = EngineerState("e1", done[-1].finish, O1.point, done, closed, break_span)
    pool = (SOS.id, *(record.id for record in records if isinstance(record, Order)))
    day = DayState(day_id="d1", at=at, basis=0, pool=pool, engineers={"e1": state}, at_s=at * 60)
    asked = []

    def evaluate(routes, changes, only):
        asked.append((dict(routes), tuple(change.record for change in changes)))
        if "e1" not in routes:
            return Evaluation(routes={})
        visit = Visit(routes["e1"][-1], at, at + 1, at + 1, at + 31, 1, 370)
        return Evaluation(routes={"e1": Route("e1", visits=(visit,))}, violations=violations)

    services = {
        "evaluate": evaluate,
        "start_point": lambda engineer: StartPoint(DEPOT),
        "path": straight,
        "query": lambda *args: None,
    }
    return FakeView(records=(E1, O1, SOS, ADDED, *records), day=day, plan=plan, services=services), asked


def routes_of(asked):
    return [routes for routes, _ in asked]


def answer_of(view, event=ADDED):
    return [change.record for change in choose_executor(Moment("after:event", event=event), view) or ()]


@pytest.mark.parametrize(("at", "break_span"), [(541, None), (542, (541, 571))], ids=["driving", "after-a-break"])
def test_an_engineer_on_the_way_is_stopped_where_he_has_got_to(at, break_span):
    view, asked = view_at(at, break_span=break_span)

    records = answer_of(view)
    left, mark = (record for record in records if isinstance(record, PositionFact))

    assert asked == [({"e1": (SOS.id,)}, tuple(records[:-1]))]
    assert StatusFact("e1", "o1", "departed", 540 * 60, "emergency-dispatch") in records
    assert StatusFact("e1", "o1", "interrupted", at * 60, "emergency-dispatch") in records
    assert (left.at_s, left.point) == (540 * 60, DEPOT)
    assert (mark.at_s, mark.point.lon) == (at * 60, 37.60)
    assert mark.point.lat == pytest.approx(55.75 + 0.01 / 3)
    assert Dispatch(SOS.id, "e1", 541, released="o1") in records


def test_the_computed_point_does_not_replace_a_phone_mark_of_the_same_second():
    view, _ = view_at(541)

    mark = next(record for record in answer_of(view) if isinstance(record, PositionFact) and record.at_s == 541 * 60)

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


def test_a_new_emergency_is_tried_behind_the_emergencies_the_engineer_has_not_left_for():
    announced = Event(id="sos0", at=530, kind=ORDER_ADDED, data={"order_id": EARLIER.id})
    view, asked = view_at(541, records=(EARLIER, announced, Dispatch(EARLIER.id, "e1", 530)))
    later = Event(id="sos", at=600, kind=ORDER_ADDED, data={"order_id": SOS.id})

    answer_of(view, later)

    assert routes_of(asked) == [{"e1": ("o1", EARLIER.id, SOS.id)}]


def planned(**routes):
    return Plan(id="p1", day_id="d1", version=1, routes=routes, params=VariantParams())


def test_an_emergency_moved_to_another_engineer_is_in_his_queue():
    announced = Event(id="sos0", at=530, kind=ORDER_ADDED, data={"order_id": EARLIER.id})
    moved = (EARLIER, announced, Dispatch(EARLIER.id, "e2", 530))
    view, asked = view_at(541, records=moved, plan=planned(e1=("o1", EARLIER.id)))
    later = Event(id="sos", at=600, kind=ORDER_ADDED, data={"order_id": SOS.id})

    answer_of(view, later)

    assert routes_of(asked) == [{"e1": ("o1", EARLIER.id, SOS.id)}]


def test_the_queue_keeps_the_order_of_dispatch_and_follows_a_moved_emergency():
    reported = ((EARLIER, 545), (SOS, 541))
    events = tuple(Event(id=order.id, at=at, kind=ORDER_ADDED, data={"order_id": order.id}) for order, at in reported)
    dispatched = (Dispatch(EARLIER.id, "e2", 545), Dispatch(SOS.id, "e1", 541))
    day = DayState(day_id="d1", at=545, basis=0, pool=(EARLIER.id, SOS.id), engineers={}, at_s=545 * 60)
    plan = planned(e1=("o1", EARLIER.id), e2=("o2",))
    view = FakeView(records=(EARLIER, SOS, *events, *dispatched), day=day, plan=plan)
    nodes = Nodes(points=(), order_node={EARLIER.id: 1, SOS.id: 2, "o1": 3, "o2": 4}, start_node={}, travel={})

    assert list(first_visit(view, nodes)) == [FirstVisit("e1", EARLIER.id)]
    assert seed(view, nodes) == {"e1": (EARLIER.id, SOS.id, "o1"), "e2": ("o2",)}


def test_an_emergency_nobody_can_take_is_written_with_its_first_violation():
    skill = message("skills-equipment", "violation.skill")
    view, _ = view_at(541, violations=(Violation(skill, order_id=SOS.id, engineer_id="e1"),))

    records = answer_of(view)

    assert [record for record in records if isinstance(record, Dispatch)] == []
    assert Unserved(SOS.id, 541, skill) in records


def test_an_emergency_without_an_engineer_on_shift_is_written_with_that_reason():
    view, _ = view_at(541, closed=True)

    assert Unserved(SOS.id, 541, message("emergency-dispatch", "no-engineer")) in answer_of(view)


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
        (executor_line("on-the-way", 541, 542, order="o1"), SOS.id, "e1"),
        (message("emergency-dispatch", "chosen"), SOS.id, "e1"),
        (message("emergency-dispatch", "from-current-point", order="o1"), SOS.id, "e1"),
    ]
    assert list(explain(left, view)) == []


def test_the_card_says_which_emergency_comes_first_and_why_nobody_took_one():
    second = Order(id="SOS2", point=DEPOT, fields={"priority": "urgent"})
    lost = Order(id="SOS3", point=DEPOT, fields={"priority": "urgent"})
    events = tuple(Event(id=order.id, at=541, kind=ORDER_ADDED, data={"order_id": order.id}) for order in (second, lost))
    reason = message("skills-equipment", "violation.skill")
    dispatched = (Dispatch(SOS.id, "e1", 541), Dispatch(second.id, "e1", 541), Unserved(lost.id, 541, reason))
    view = FakeView(records=(SOS, second, lost, ADDED, *events, *dispatched))
    visits = (Visit(SOS.id, 541, 542, 542, 572), Visit(second.id, 572, 573, 573, 603))
    planned = Evaluation(routes={"e1": Route("e1", visits=visits)})

    lines = [(line.order_id, line.message) for line in explain(planned, view)]

    assert lines == [
        (lost.id, message("emergency-dispatch", "nobody")),
        (lost.id, reason),
        (SOS.id, executor_line("free", 541, 542)),
        (SOS.id, message("emergency-dispatch", "chosen")),
        (second.id, message("emergency-dispatch", "queued", order=SOS.id)),
        (second.id, executor_line("free", 541, 573)),
    ]


def executor_line(state, at, start, **order):
    return message(
        "emergency-dispatch", "executor", engineer="e1", at=at, state=state, start=start, arrive=start, **order
    )


def rated_reviews(args, view):
    stars = REVIEWS["toy-executor"].get(args["engineer_id"], {})
    return [{"stars": star} for star, count in stars.items() for _ in range(count)]


RATED = module(
    "toy-executor-reviews",
    lambda api: api.add("queries", Query(rated_reviews, ReviewsArgs, list[Review]), key="of"),
    provides=("reviews",),
    queries={"of": query_spec(ReviewsArgs, list[Review])},
)


def executor_day(tmp_path, monkeypatch, rated):
    """День toy-executor с настоящими правилами; rated добавляет отзывы и плагин rating в слой деплойера."""
    runtime, presets = toy_day(tmp_path, monkeypatch, "toy-executor")
    if not rated:
        return runtime, presets
    monkeypatch.setitem(sys.modules, RATED.__name__, RATED)
    plugins = (*runtime.deployer.plugins, RATED.MANIFEST.id, "rating")
    deployer = runtime.deployer.model_copy(update={"plugins": plugins})
    registry = cache(lambda chosen: loader.load(chosen, deployer, DATA_DIR, tmp_path / "cache"))
    runtime.store.save()
    runtime.store.close()
    store = open_store(tmp_path / "store", registry(plugins).record_types())
    return replace(runtime, store=store, deployer=deployer, registry=registry), presets


@pytest.mark.parametrize(("rated", "chosen"), [(True, "EX-C"), (False, "EX-B")], ids=["rating", "no-rating"])
def test_equal_start_goes_to_the_higher_tier_then_shorter_trip(tmp_path, monkeypatch, rated, chosen):
    runtime, presets = executor_day(tmp_path, monkeypatch, rated)

    outcome, _ = fire(runtime, select_first_plan(runtime), presets, 0)
    [dispatch] = [change.record for change in outcome.changes if isinstance(change.record, Dispatch)]
    starts = {
        engineer_id: visit.start
        for engineer_id, route in outcome.evaluation.routes.items()
        for visit in route.visits
        if visit.order_id == "EX-U"
    }

    assert dispatch.engineer_id == chosen
    assert starts == {chosen: starts[chosen]}


def option(engineer_id, start, travel_m):
    return Route(engineer_id, visits=(Visit(SOS.id, 600, start, start, start + 30, travel_m=travel_m),))


@pytest.mark.parametrize(
    ("routes", "tiers", "violations", "chosen"),
    [
        ((option("e1", 620, 900), option("e2", 620, 800)), {"e1": "good", "e2": "good"}, (), "e2"),
        ((option("e1", 620, 900), option("e2", 620, 800)), {"e1": "good", "e2": "lower"}, (), "e1"),
        ((option("e1", 620, 900), option("e2", 619, 9000)), {"e1": "excellent", "e2": "lower"}, (), "e2"),
        ((option("e1", 610, 100), option("e2", 620, 900)), {"e1": "excellent"}, ("e1",), "e2"),
    ],
    ids=["same-tier-shorter-trip", "higher-tier", "earlier-start", "no-skill-never"],
)
def test_the_executor_is_the_earliest_start_then_the_tier_then_the_trip(routes, tiers, violations, chosen):
    skill = message("skills-equipment", "violation.skill")
    evaluation = Evaluation(
        routes={route.engineer_id: route for route in routes},
        violations=tuple(Violation(skill, order_id=SOS.id, engineer_id=engineer_id) for engineer_id in violations),
    )

    assert earliest(evaluation, {route.engineer_id: (SOS.id,) for route in routes}, SOS.id, tiers) == chosen


def refused(engineer_id):
    return Violation(message("kernel", "violation.allowed"), order_id=SOS.id, engineer_id=engineer_id)


def held(engineer_id, key="violation.range", order_id=None):
    return Violation(message("kernel", key), order_id=order_id, engineer_id=engineer_id)


DUPLICATE = Violation(message("kernel", "violation.duplicate"), order_id=SOS.id)


@pytest.mark.parametrize(
    ("violations", "reason"),
    [
        ((refused("e1"), refused("e2"), DUPLICATE), message("emergency-dispatch", "no-engineer")),
        ((held("e3", "violation.past"), refused("e1"), refused("e2")), message("emergency-dispatch", "no-engineer")),
        ((held("e1"), held("e2"), DUPLICATE), message("kernel", "violation.range")),
        (
            (refused("e1"), held("e2", "violation.break"), held("e2", "violation.order-window", SOS.id), DUPLICATE),
            message("kernel", "violation.order-window"),
        ),
    ],
    ids=["nobody-may-take-it", "off-shift-is-no-candidate", "held-by-other-rules", "own-violation-first"],
)
def test_the_reason_nobody_took_the_emergency_comes_from_a_candidate_who_may_take_it(violations, reason):
    candidates = {"e1": (SOS.id,), "e2": (SOS.id,)}

    assert refusal(Evaluation(routes={}, violations=violations), candidates, SOS.id) == reason


def test_the_plugin_graph_shows_that_rating_breaks_equal_starts():
    plugins = (start_office, engine_ortools, rating, emergency_dispatch)
    statuses = loader.resolve([plugin.MANIFEST for plugin in plugins])

    assert statuses[-1].providers.get("rating") == "rating"
