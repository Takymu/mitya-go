"""Стресс-проверка на виде в памяти: настройки, адреса, худший момент, потери, отмена, ход и запрос отчёта."""

import threading
from dataclasses import replace

import pytest
from pydantic import ValidationError

from planner.kernel.api import Outcome
from planner.kernel.changes import Block
from planner.kernel.evaluation import Evaluation
from planner.kernel.messages import message
from planner.kernel.records import (
    DayState,
    Engineer,
    EngineerState,
    Order,
    Plan,
    Point,
    Route,
    Visit,
)
from planner.kernel.settings import VariantParams
from planner.kernel.vocabulary import Instance, OrderSpec, Search, Solution
from planner.plugins.emergency_stress.report import Cell, Report, read_report, sorted_cells
from planner.plugins.emergency_stress.stress import RUNNING, Settings, addresses, moments, stress

from tests.kernel.fakes import FakeView

DAY = "d1"
POINTS = {
    "o1": Point(55.70, 37.60),
    "o2": Point(55.72, 37.62),
    "o3": Point(55.74, 37.64),
    "o5": Point(55.76, 37.66),
    "o10": Point(55.78, 37.68),
}
ORDERS = tuple(Order(id=name, point=point) for name, point in POINTS.items())
ENGINEERS = (
    Engineer(id="e1", name="Иванов", mode="car", fields={"shift_start": 600, "shift_end": 1200}),
    Engineer(id="e2", name="Петров", mode="car", fields={"shift_start": 600, "shift_end": 1200}),
)
BASE = Plan(
    id="p1", day_id=DAY, version=1, routes={"e1": ("o1", "o2"), "e2": ("o3",)}, params=VariantParams(), status="selected"
)
INSTANCE = Instance(
    id="i1",
    travel={},
    orders=tuple(OrderSpec(id=name, node=index, service_min=30) for index, name in enumerate(POINTS)),
    routes=(),
    search=Search(time_limit_s=1, no_improve_s=1, seed=0),
)


def day(at=0):
    state = EngineerState("e1", at, POINTS["o1"], ())
    return DayState(day_id=DAY, at=at, basis=0, pool=tuple(POINTS), engineers={"e1": state}, at_s=at * 60)


def plan_with(routes):
    return Plan(id="p1", day_id=DAY, version=1, routes=routes, params=VariantParams())


def replan_at(start, routes=None, lost=()):
    """Пересчёт копии: авария начинает работу в минуту start и вытесняет заявки lost."""
    calls = []

    def service(events, changes, time_limit_s=None):
        event = events[0]
        sos = changes[0].record
        calls.append((event, sos, time_limit_s))
        start_min = start(event.at) if callable(start) else start
        if start_min is None:
            return Block(message("kernel", "budget.spent"))
        after = routes or BASE.routes
        after = {key: tuple(item for item in orders if item not in lost) for key, orders in after.items()}
        visit = Visit(sos.id, start_min, start_min, start_min, start_min + 60)
        placed = {**after, "e1": (*after.get("e1", ()), sos.id)}
        return Outcome(
            plan=plan_with(after),
            instance=INSTANCE,
            solution=Solution(instance_id="i1", routes=placed),
            evaluation=Evaluation(routes={"e1": Route("e1", visits=(visit,))}),
        )

    return service, calls


def view_of(service, records=ORDERS, plan=BASE, cancel=None, reports=(), plans=()):
    return FakeView(
        records=(*records, *ENGINEERS, *reports, *plans),
        day=day(),
        plan=plan,
        settings={},
        cancel=cancel or threading.Event(),
        services={"replan": service, "report": lambda fraction, note=None: None},
    )


def test_settings_have_the_defaults_of_the_plugin():
    settings = Settings()

    assert (settings.addresses, settings.moments, settings.duration_min, settings.skill, settings.budget_s) == (
        10,
        (630, 750, 870, 990, 1110, 1170),
        60,
        "emergency",
        5,
    )


@pytest.mark.parametrize(
    "values",
    [
        {"addresses": 0},
        {"addresses": 51},
        {"moments": (630, 1440)},
        {"moments": (-1,)},
        {"duration_min": 0},
        {"budget_s": 0},
        {"budget_s": 61},
        {"addresses": 50, "moments": tuple(range(600, 1400, 60)), "budget_s": 1},
        {"moments": ()},
    ],
    ids=[
        "no-addresses",
        "too-many-addresses",
        "moment-past-day",
        "negative-moment",
        "no-duration",
        "no-budget",
        "budget-too-long",
        "over-compute-cap",
        "no-moments",
    ],
)
def test_settings_out_of_range_are_refused(values):
    with pytest.raises(ValidationError):
        Settings.model_validate(values)


def test_addresses_are_sorted_by_id_and_evenly_spaced():
    view = view_of(replan_at(0)[0])

    assert [order.id for order in addresses(view, 3)] == ["o1", "o2", "o5"]
    assert [order.id for order in addresses(view, 1)] == ["o1"]
    assert [order.id for order in addresses(view, 50)] == ["o1", "o10", "o2", "o3", "o5"]


def test_moments_are_sorted_without_repeats():
    assert Settings(moments=(750, 630, 750)).moments == (630, 750)


def test_moments_before_the_shift_and_from_its_end_are_skipped():
    view = view_of(replan_at(0)[0])

    assert moments(view, Settings(moments=(599, 600, 603, 1200, 1201))) == (600, 603)


def test_the_worst_moment_is_named_and_comes_first():
    service, _ = replan_at(lambda at: at + (120 if at == 900 else 10))
    view = view_of(service)

    report = stress({"addresses": 1, "moments": [600, 900], "budget_s": 1}, view)[0].record

    assert (report.worst_at, report.worst_address) == (900, "o1")
    assert [(cell.moment, cell.reaction) for cell in report.cells] == [(900, 120), (600, 10)]


def test_a_lost_order_of_the_previous_plan_is_counted():
    service, _ = replan_at(610, lost=("o2",))
    view = view_of(service)

    report = stress({"addresses": 1, "moments": [600], "budget_s": 1}, view)[0].record

    assert [(cell.reaction, cell.lost) for cell in report.cells] == [(10, 1)]


def test_an_order_the_copy_no_longer_has_is_not_lost():
    service, _ = replan_at(610, lost=("o2",))
    view = view_of(service)
    closed = INSTANCE.model_copy(update={"orders": tuple(spec for spec in INSTANCE.orders if spec.id != "o2")})

    def without_o2(events, changes, time_limit_s=None):
        return replace(service(events, changes, time_limit_s), instance=closed)

    report = stress({"addresses": 1, "moments": [600]}, replace(view, services={**view.services, "replan": without_o2}))

    assert report[0].record.cells[0].lost == 0


def test_the_budget_of_the_settings_reaches_each_replan():
    service, calls = replan_at(610)

    stress({"addresses": 2, "moments": [600], "budget_s": 3}, view_of(service))

    assert [limit for _, _, limit in calls] == [3, 3]


def test_a_failed_replan_keeps_its_reason_and_is_never_the_worst():
    service, _ = replan_at(lambda at: None if at == 900 else at + 10)
    view = view_of(service)

    report = stress({"addresses": 1, "moments": [600, 900]}, view)[0].record

    assert (report.worst_at, report.failed) == (600, 1)
    assert [(cell.moment, cell.failure) for cell in report.cells] == [(600, None), (900, "kernel.budget.spent")]


def test_work_before_the_emergency_is_an_error_not_a_zero_reaction():
    service, _ = replan_at(lambda at: at - 5)

    report = stress({"addresses": 1, "moments": [600]}, view_of(service))[0].record

    assert [(cell.reaction, cell.failure) for cell in report.cells] == [(None, "emergency-stress.before-event")]
    assert report.worst_at is None


def test_the_synthetic_order_copies_the_work_types_of_an_emergency_and_takes_a_free_id():
    service, calls = replan_at(610)
    typical = Order(id="a1", point=POINTS["o1"], fields={"priority": "urgent", "work_type": "Авария", "hd_type": "Сбой"})
    taken = Order(id="SOS-STRESS-600-a1", point=None)
    view = view_of(service, records=(typical, taken))

    stress({"addresses": 1, "moments": [600]}, view)

    sos = calls[0][1]
    assert sos.id == "SOS-STRESS-600-a1-1"
    assert (sos.fields["work_type"], sos.fields["hd_type"], sos.fields["skill"]) == ("Авария", "Сбой", "emergency")


def test_a_plan_that_is_not_selected_is_refused():
    service, _ = replan_at(610)
    view = view_of(service, plan=replace(BASE, status="draft"))

    assert stress({}, view) == Block(message("emergency-stress", "not-selected"))


def test_a_second_run_at_the_same_time_is_refused():
    service, _ = replan_at(610)

    with RUNNING:
        assert stress({}, view_of(service)) == Block(message("emergency-stress", "busy"))


def test_a_cancelled_operation_stops_between_pairs_and_writes_nothing():
    cancel = threading.Event()
    service, calls = replan_at(610)
    original = service

    def stopping(events, changes, time_limit_s=None):
        cancel.set()
        return original(events, changes, time_limit_s)

    view = view_of(stopping, cancel=cancel)

    assert stress({"addresses": 2, "moments": [600, 900], "budget_s": 1}, view) == []
    assert len(calls) == 1


def test_progress_grows_to_one_after_each_pair():
    fractions = []
    service, _ = replan_at(610)
    reporting = {"replan": service, "report": lambda fraction, note=None: fractions.append(fraction)}
    view = replace(view_of(service), services=reporting)

    stress({"addresses": 2, "moments": [600, 900], "budget_s": 1}, view)

    assert fractions == [0.25, 0.5, 0.75, 1.0]


def test_without_a_plan_the_operation_is_refused():
    service, _ = replan_at(610)
    view = view_of(service, plan=None)

    assert stress({}, view) == Block(message("emergency-stress", "no-plan"))


def reports_view(plan, reports, plans=()):
    return FakeView(records=(*reports, *plans), day=day(), plan=plan, services={})


def test_the_query_returns_the_report_of_the_current_plan():
    current = Report(id="p1", version=1, cells=(Cell(600, "o1", 10, 0),))
    plans = (BASE,)

    answer = read_report({}, reports_view(BASE, (current,), plans))

    assert (answer.plan_id, answer.stale) == ("p1", False)
    assert [cell.moment for cell in answer.cells] == [600]


def test_the_query_marks_a_report_of_another_plan_as_stale():
    old = Report(id="p0", cells=(Cell(600, "o1", 10, 0),))
    old_plan = Plan(id="p0", day_id=DAY, version=1, routes={"e1": ("o1",)}, params=VariantParams())
    newer = Plan(id="p1", day_id=DAY, version=2, routes={"e1": ("o1", "o2")}, params=VariantParams())

    answer = read_report({}, FakeView(records=(old, old_plan, newer), day=day(), plan=newer, services={}))

    assert (answer.plan_id, answer.stale) == ("p0", True)


def test_the_table_is_sorted_with_the_worst_cell_first():
    cells = (Cell(600, "o1", 20, 0), Cell(700, "o2", 10, 1), Cell(800, "o3", None, 0))

    assert sorted_cells(cells) == (Cell(800, "o3", None, 0), Cell(700, "o2", 10, 1), Cell(600, "o1", 20, 0))


def test_the_query_marks_a_report_of_an_older_version_of_the_same_plan_as_stale():
    report = Report(id="p1", version=1, cells=(Cell(600, "o1", 10, 0),))
    edited = replace(BASE, version=2)

    answer = read_report({}, reports_view(edited, (report,), (edited,)))

    assert (answer.plan_id, answer.version, answer.stale) == ("p1", 1, True)


def test_the_query_prefers_the_report_of_an_ancestor_to_a_newer_unrelated_one():
    parent = Plan(id="p0", day_id=DAY, version=1, routes={}, params=VariantParams())
    child = replace(BASE, id="p2", parent_id="p0")
    ancestral = Report(id="p0", version=1, made="2026-10-19T09:00:00")
    unrelated = Report(id="p9", version=7, made="2026-10-19T10:00:00")

    answer = read_report({}, reports_view(child, (ancestral, unrelated), (parent, child)))

    assert (answer.plan_id, answer.stale) == ("p0", True)
