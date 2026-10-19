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
        (555, (("departed", 9, 10),), (550, 560, 570, 630)),
        (566, (("departed", 9, 25),), (565, 565, 570, 630)),
        (565, (("departed", 9, 0), ("arrived", 9, 15)), (540, 555, 570, 630)),
        (581, (("departed", 9, 0), ("arrived", 9, 15), ("started", 9, 40)), (540, 555, 580, 630)),
        (645, (("departed", 9, 0), ("started", 10, 40)), (540, 540, 640, 640)),
    ],
    ids=["on-time", "late-start", "after-planned-arrival", "arrived", "started", "started-late"],
)
def test_a_visit_in_progress_takes_its_missing_stages_from_the_plan_not_before_the_last_fact(
    tmp_path, minute, facts, stages
):
    visit = visit_at(tmp_path, minute, *(_status("e1", "o1", status, hh, mm) for status, hh, mm in facts))

    assert (visit.depart, visit.arrive, visit.start, visit.finish) == stages
    assert visit.travel_min == stages[1] - stages[0] and visit.frozen
