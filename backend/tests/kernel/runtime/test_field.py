from dataclasses import replace

from planner.kernel import KERNEL
from planner.kernel.changes import Put
from planner.kernel.messages import message
from planner.kernel.records import Point, PositionFact, StatusFact
from planner.kernel.runtime.commands import Rejected
from planner.kernel.runtime.read import answer

from tests.kernel.runtime import test_end_to_end as toys
from tests.kernel.runtime.test_end_to_end import CLOCK, DISPATCHER

runtime = toys.runtime
selected = toys.selected


def field_at(runtime, **args):
    return answer(runtime, DISPATCHER, "kernel.field", {"day_id": "d1", **args})


def day_at(runtime, minute):
    return answer(runtime, DISPATCHER, "kernel.day", {"day_id": "d1", "at_s": minute * 60})


def record(runtime, *items):
    runtime.store.apply("d1", DISPATCHER, "test.record", [Put(item) for item in items], CLOCK)


def test_unknown_day_is_rejected_as_missing(runtime):
    found = answer(runtime, DISPATCHER, "kernel.field", {"day_id": "nope"})

    assert found == Rejected(reasons=(message(KERNEL, "day.missing", day="nope"),))


def test_marks_are_in_time_order_per_engineer_with_since_and_limit(runtime):
    record(
        runtime,
        PositionFact("e1", 30720, Point(55.73, 37.63)),
        PositionFact("e1", 30600, Point(55.71, 37.61)),
        PositionFact("e2", 30630, Point(55.74, 37.64)),
        PositionFact("e1", 30660, Point(55.72, 37.62)),
    )

    record(runtime, replace(toys.DAY, fields={"clock_s": 30720}))

    view = field_at(runtime)
    filtered = field_at(runtime, since_s=30630)
    limited = field_at(runtime, limit_per_engineer=2)

    assert [mark.t_s for mark in view.engineers["e1"].marks] == [30600, 30660, 30720]
    assert [mark.t_s for mark in view.engineers["e2"].marks] == [30630]
    assert view.engineers["e1"].last_mark_s == 30720 and view.engineers["e2"].last_mark_s == 30630
    assert [mark.t_s for mark in filtered.engineers["e1"].marks] == [30660, 30720]
    assert filtered.engineers["e2"].marks == () and filtered.engineers["e2"].last_mark_s == 30630
    assert [mark.t_s for mark in limited.engineers["e1"].marks] == [30660, 30720]


def test_latest_status_comes_from_facts_only_even_when_the_plan_says_onsite(runtime, selected):
    record(
        runtime,
        StatusFact("e1", "o1", "departed", 540 * 60),
        StatusFact("e1", "o1", "arrived", 545 * 60),
        StatusFact("e1", "o1", "started", 550 * 60),
    )

    record(runtime, replace(toys.DAY, fields={"clock_s": 550 * 60}))

    facts = field_at(runtime)
    planned = day_at(runtime, 550)

    assert planned.engineers["e2"].status == "onsite"
    assert facts.engineers["e2"].status is None
    assert facts.engineers["e1"].status is not None
    assert (facts.engineers["e1"].status.status, facts.engineers["e1"].status.order_id) == ("started", "o1")
    assert facts.engineers["e1"].status.t_s == 550 * 60


def test_a_departed_visit_is_not_finished_and_a_finished_fact_marks_it(runtime):
    record(runtime, StatusFact("e1", "o1", "departed", 540 * 60))

    departed = day_at(runtime, 560).actual["e1"].visits[0]

    record(runtime, StatusFact("e1", "o1", "finished", 555 * 60))
    finished = day_at(runtime, 560).actual["e1"].visits[0]

    assert departed.order_id == "o1" and departed.finished is False
    assert finished.order_id == "o1" and finished.finished is True


def test_an_interrupted_visit_is_not_finished(runtime):
    record(
        runtime,
        StatusFact("e2", "o2", "departed", 540 * 60),
        StatusFact("e2", "o2", "arrived", 545 * 60),
        StatusFact("e2", "o2", "interrupted", 550 * 60),
    )

    visit = day_at(runtime, 560).actual["e2"].visits[0]

    assert visit.order_id == "o2" and visit.finished is False


def test_field_hides_future_positions_and_statuses_before_selecting_the_latest(runtime):
    record(
        runtime,
        replace(toys.DAY, fields={"clock_s": 9 * 3600}),
        PositionFact("e1", 8 * 3600, Point(55.71, 37.61)),
        PositionFact("e1", 18 * 3600, Point(55.72, 37.62)),
        StatusFact("e1", "o1", "started", 8 * 3600),
        StatusFact("e1", "o1", "finished", 18 * 3600),
    )

    engineer = field_at(runtime).engineers["e1"]

    assert [mark.t_s for mark in engineer.marks] == [8 * 3600]
    assert engineer.last_mark_s == 8 * 3600
    assert engineer.status.status == "started"
    assert engineer.status.t_s == 8 * 3600


def test_live_field_keeps_the_latest_window_and_last_seen_without_returned_marks(runtime):
    record(
        runtime,
        replace(toys.DAY, fields={"clock_s": 600}),
        *(PositionFact("e1", at_s, Point(55.71, 37.61)) for at_s in range(1, 602)),
    )

    live = field_at(runtime).engineers["e1"]
    empty = field_at(runtime, since_s=600).engineers["e1"]
    hidden = field_at(runtime, limit_per_engineer=0).engineers["e1"]
    page = field_at(runtime, since_s=100, limit_per_engineer=2).engineers["e1"]

    assert len(live.marks) == 500
    assert (live.marks[0].t_s, live.marks[-1].t_s, live.last_mark_s) == (101, 600, 600)
    assert empty.marks == hidden.marks == ()
    assert empty.last_mark_s == hidden.last_mark_s == 600
    assert [mark.t_s for mark in page.marks] == [101, 102]
    assert page.last_mark_s == 600
