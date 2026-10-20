import pytest

from planner.kernel.records import Engineer, Order, Point, Route, Visit
from planner.kernel.runtime.store import day_state
from tests.kernel.runtime.test_store import _day_with, _status

OFFICE = Point(55.75, 37.60)
PLANNED = Route("e1", (Visit("o1", 540, 560, 570, 630, travel_min=20, travel_m=4000),))


def visit_at(tmp_path, minute, *facts):
    records = _day_with(tmp_path, Engineer("e1", "Ivanov", "car"), Order("o1", OFFICE), *facts)
    return day_state(records, {"e1": PLANNED}, at_s=minute * 60, basis=1).engineers["e1"].done[0]


@pytest.mark.parametrize(
    ("minute", "facts", "stages"),
    [
        (555, (("departed", 9, 0),), (540, 560, 570, 630)),
        (555, (("departed", 9, 10),), (550, 570, 570, 630)),
        (566, (("departed", 9, 25),), (565, 585, 585, 645)),
        (565, (("departed", 9, 0), ("arrived", 9, 15)), (540, 555, 570, 630)),
        (581, (("departed", 9, 0), ("arrived", 9, 15), ("started", 9, 40)), (540, 555, 580, 640)),
        (645, (("departed", 9, 0), ("started", 10, 40)), (540, 540, 640, 700)),
    ],
    ids=["on-time", "late-start", "after-planned-arrival", "arrived", "started", "started-late"],
)
def test_a_visit_in_progress_shifts_its_missing_stages_from_the_last_fact_by_the_planned_durations(
    tmp_path, minute, facts, stages
):
    visit = visit_at(tmp_path, minute, *(_status("e1", "o1", status, hh, mm) for status, hh, mm in facts))

    assert (visit.depart, visit.arrive, visit.start, visit.finish) == stages
    assert visit.travel_min == stages[1] - stages[0] and visit.frozen


def engineer_at(tmp_path, planned, minute, *facts):
    orders = (Order(visit.order_id, OFFICE) for visit in planned.visits)
    records = _day_with(tmp_path, Engineer("e1", "Ivanov", "car"), *orders, *(_status("e1", *fact) for fact in facts))
    return day_state(records, {"e1": planned}, at_s=minute * 60, basis=1)


@pytest.mark.parametrize(
    ("minute", "free_at", "break_span"),
    [(779, 779, None), (780, 825, (780, 825)), (790, 825, (780, 825)), (830, 830, (780, 825))],
    ids=["before-lunch", "lunch-start", "during-lunch", "after-lunch"],
)
def test_an_engineer_is_free_only_after_an_already_started_lunch_ends(tmp_path, minute, free_at, break_span):
    planned = Route("e1", break_span=(780, 825))

    state = engineer_at(tmp_path, planned, minute).engineers["e1"]

    assert state.break_span == break_span
    assert state.free_at == free_at


def stages_of(state):
    return [(visit.order_id, visit.depart, visit.arrive, visit.start, visit.finish) for visit in state.done]


@pytest.mark.parametrize(
    ("minute", "facts", "arrive"),
    [(545, (("o1", "departed", 8, 40),), 540), (545, (("o1", "departed", 8, 40), ("o1", "arrived", 8, 58)), 538)],
    ids=["departed-early", "arrived-early"],
)
def test_an_early_engineer_does_not_start_before_the_planned_start(tmp_path, minute, facts, arrive):
    planned = Route("e1", (Visit("o1", 540, 560, 560, 620, travel_min=20, travel_m=4000),))

    state = engineer_at(tmp_path, planned, minute, *facts).engineers["e1"]

    assert stages_of(state) == [("o1", 520, arrive, 560, 620)] and state.free_at == 620


@pytest.mark.parametrize(
    ("departed", "stages"),
    [((11, 50), (710, 780, 780, 840)), ((12, 15), (735, 775, 775, 835)), ((12, 40), (760, 800, 800, 860))],
    ids=["before-the-break", "during-the-break", "after-the-break"],
)
def test_a_break_planned_on_the_leg_is_counted_once_after_a_late_departure(tmp_path, departed, stages):
    leg = Visit("o1", 700, 770, 770, 830, travel_min=40, travel_m=4000)
    planned = Route("e1", (leg,), break_span=(720, 750))

    state = engineer_at(tmp_path, planned, stages[0] + 5, ("o1", "departed", *departed)).engineers["e1"]

    assert stages_of(state) == [("o1", *stages)] and state.free_at == stages[3]


@pytest.mark.parametrize(
    ("departed", "minute", "stages", "pool"),
    [
        ((9, 0), 625, [("o1", 540, 560, 560, 620), ("o2", 620, 640, 640, 700)], ()),
        ((10, 0), 625, [("o1", 600, 620, 620, 680)], ("o2",)),
        ((10, 0), 690, [("o1", 600, 620, 620, 680), ("o2", 680, 700, 700, 760)], ()),
    ],
    ids=["on-time", "still-at-the-late-visit", "left-the-late-visit"],
)
def test_the_next_visit_without_facts_leaves_only_after_the_late_visit_ends(tmp_path, departed, minute, stages, pool):
    planned = Route(
        "e1",
        (
            Visit("o1", 540, 560, 560, 620, travel_min=20, travel_m=4000),
            Visit("o2", 620, 640, 640, 700, travel_min=20, travel_m=4000),
        ),
    )

    state = engineer_at(tmp_path, planned, minute, ("o1", "departed", *departed))

    assert stages_of(state.engineers["e1"]) == stages and state.pool == pool
