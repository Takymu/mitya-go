from dataclasses import replace

import pytest
from planner.kernel.records import Engineer, Order, Point
from planner.kernel.vocabulary import FEATURES, SoftBound, Supports, Window

from tests.kernel.runtime.test_end_to_end import module
from tests.plugins.time_windows.kernel import TOYS, make_runtime, view_of

DAY_SHIFT = {"skills": ["connection", "local"], "shift_start": 600, "shift_end": 1080}
LATE_SHIFT = {"skills": ["local"], "shift_start": 840, "shift_end": 1320}
ENGINEERS = (
    Engineer(id="e1", name="Иванов", mode="car", fields=DAY_SHIFT),
    Engineer(id="e2", name="Петров", mode="car", fields=LATE_SHIFT),
)
MORNING = Order(id="o1", point=Point(55.76, 37.60), fields={"skill": "local", "window_start": 600, "window_end": 720})
EVENING = Order(id="o2", point=Point(55.77, 37.60), fields={"skill": "local", "window_start": 1200, "window_end": 1320})
URGENT = Order(
    id="o3",
    point=Point(55.78, 37.60),
    fields={"skill": "local", "window_start": 540, "window_end": 1320, "priority": "urgent"},
)
NIGHT = Order(
    id="o4",
    point=Point(55.79, 37.60),
    fields={"skill": "local", "window_start": 1300, "window_end": 1320, "duration_min": 60},
)
FAR = Order(id="o5", point=Point(56.75, 37.60), fields={"skill": "connection", "window_start": 600, "window_end": 700})


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    return make_runtime(tmp_path, monkeypatch, ENGINEERS, (MORNING, EVENING, URGENT, NIGHT, FAR))


def specs(view):
    instance = view.instance()
    return {spec.id: spec for spec in instance.orders}, {spec.id: spec for spec in instance.routes}


def test_customer_windows_and_shifts_bound_the_plan(runtime):
    orders, routes = specs(view_of(runtime))

    assert orders["o1"].window == Window(start=600, end=720)
    assert {route_id: spec.window for route_id, spec in routes.items()} == {
        "e1": Window(start=600, end=1080),
        "e2": Window(start=840, end=1320),
    }


def test_the_initial_plan_prices_no_start_and_leaves_the_emergency_wait_to_coverage_tiers(runtime):
    orders, _ = specs(view_of(runtime))

    assert orders["o3"].window == Window(start=540, end=1320) and orders["o3"].soft_upper is None
    assert orders["o1"].soft_upper is None


def test_the_initial_plan_keeps_customer_windows_hard_even_when_rescheduling_is_on(runtime):
    orders, _ = specs(view_of(runtime, {"time-windows": {"reschedule": True}}))

    assert orders["o1"].window == Window(start=600, end=720) and orders["o1"].soft_upper is None


def test_a_replan_may_move_a_visit_past_the_window_at_a_price_when_the_dispatcher_allows(runtime):
    view = replace(view_of(runtime, {"time-windows": {"reschedule": True}}), replanning=True)

    orders, _ = specs(view)

    assert orders["o1"].window == Window(start=600, end=1320)
    assert orders["o1"].soft_upper == SoftBound(at=720, tier="km", per_min=5_000)
    assert orders["o3"].soft_upper is None


MORNING_WINDOW = {"skill": "local", "window_start": 600, "window_end": 720}
EMERGENCIES = pytest.mark.parametrize(
    "emergency", [{"priority": "urgent"}, {"priority": "normal", "priority_tier": 1}], ids=["urgent", "first-tier"]
)


def rescheduled_urgent(tmp_path, monkeypatch, emergency, plugins=(), kernel=None):
    order = Order(id="o3", point=URGENT.point, fields={**MORNING_WINDOW, **emergency})
    runtime = make_runtime(tmp_path, monkeypatch, ENGINEERS, (order,), engines=plugins, kernel=kernel)
    orders, _ = specs(replace(view_of(runtime, {"time-windows": {"reschedule": True}}), replanning=True))
    return orders["o3"]


@EMERGENCIES
def test_a_replan_keeps_an_emergency_window_hard_when_nothing_prices_the_emergency_wait(
    tmp_path, monkeypatch, emergency
):
    urgent = rescheduled_urgent(tmp_path, monkeypatch, emergency)

    assert urgent.window == Window(start=600, end=720) and urgent.soft_upper is None


@EMERGENCIES
def test_a_replan_moves_an_emergency_past_its_window_only_at_the_wait_price_of_coverage_tiers(
    tmp_path, monkeypatch, emergency
):
    urgent = rescheduled_urgent(tmp_path, monkeypatch, emergency, ("coverage-tiers",))

    assert urgent.window == Window(start=600, end=1320)
    assert urgent.soft_upper == SoftBound(at=600, tier="km", per_min=50)


@pytest.mark.parametrize("tiers", [("coverage", "engineers", "km"), ("emergency", "coverage", "engineers")])
def test_a_replan_keeps_an_emergency_window_hard_when_the_tiers_drop_the_wait_price_of_coverage_tiers(
    tmp_path, monkeypatch, tiers
):
    urgent = rescheduled_urgent(tmp_path, monkeypatch, {"priority": "urgent"}, ("coverage-tiers",), {"tiers": tiers})

    assert urgent.window == Window(start=600, end=720) and urgent.soft_upper is None


def test_a_plan_saved_with_the_former_emergency_price_still_opens_and_the_price_changes_nothing(runtime):
    saved = {"time-windows": {"reschedule": True, "urgent_late_per_min": 50}}

    orders, _ = specs(replace(view_of(runtime, saved), replanning=True))

    assert orders["o1"].soft_upper == SoftBound(at=720, tier="km", per_min=5_000)
    assert orders["o3"].soft_upper is None


def test_an_engine_that_cannot_price_lateness_keeps_customer_windows_hard_in_a_replan(runtime):
    unpriced = Supports(features=FEATURES - {"soft-start-upper"})
    view = replace(view_of(runtime, {"time-windows": {"reschedule": True}}), replanning=True, supports=unpriced)

    orders, _ = specs(view)

    assert orders["o1"].window == Window(start=600, end=720)


def lines(view, routes, orders):
    found = view.explain(view.evaluate(routes))
    return [
        (line.order_id, view.text(line.message))
        for line in found
        if line.topic == "windows" and line.order_id in orders
    ]


def test_a_placed_visit_shows_its_window_arrival_and_start(runtime):
    assert lines(view_of(runtime), {"e1": ["o1"]}, ("o1",)) == [
        ("o1", "Окно 10:00-12:00: прибытие 10:03, начало 10:03")
    ]


def test_a_visit_moved_past_the_window_shows_the_delay_and_counts_in_the_metrics(runtime):
    view = replace(view_of(runtime, {"time-windows": {"reschedule": True}}), replanning=True)

    evaluation = view.evaluate({"e2": ["o1"]})

    assert lines(view, {"e2": ["o1"]}, ("o1",)) == [("o1", "Начало 14:03 позже конца окна 12:00: опоздание 123 мин")]
    assert {metric.key: metric.value for metric in evaluation.metrics if metric.key.startswith("time-windows.")} == {
        "time-windows.late-orders": 1,
        "time-windows.late-min": 123,
    }


def test_an_unplaced_order_says_whether_the_shifts_or_the_road_leave_no_time(runtime):
    assert lines(view_of(runtime), {}, ("o1", "o2", "o3", "o4", "o5")) == [
        ("o4", "Окно 21:40-22:00 и 60 мин работы не помещаются в смены инженеров, которые могут взять заявку"),
        ("o5", "До адреса 111 км: даже самый быстрый инженер доедет за 222 мин и не успеет к концу окна 11:40"),
    ]


def test_an_order_whose_window_is_over_before_anyone_is_free_says_so_and_not_that_shifts_mismatch(runtime):
    assert lines(view_of(runtime, at_s=50_400), {}, ("o1",)) == [
        ("o1", "Окно 10:00-12:00 заканчивается раньше, чем освобождаются инженеры, которые могут взять заявку")
    ]


@pytest.mark.parametrize(
    ("window", "count", "probes", "reasons"),
    [((600, 1080), 12, 4, 0), ((1060, 1320), 1, 1, 1)],
    ids=["fitting", "nobody-fits"],
)
def test_unplaced_orders_are_probed_together_on_all_engineers(tmp_path, monkeypatch, window, count, probes, reasons):
    asked = []
    counted = module("toy-count", lambda api: api.add("checks", lambda evaluation, view: asked.append(1) or ()))
    crew = tuple(Engineer(id=f"e{index}", name=f"И{index}", mode="car", fields=DAY_SHIFT) for index in range(3))
    fields = {"skill": "local", "window_start": window[0], "window_end": window[1], "duration_min": 60}
    orders = tuple(Order(id=f"o{index}", point=Point(55.70 + index / 100, 37.60), fields=fields) for index in range(count))
    view = view_of(make_runtime(tmp_path, monkeypatch, crew, orders, toys=(*TOYS, counted)))
    evaluation = view.evaluate({})
    asked.clear()

    found = [line for line in view.explain(evaluation) if line.topic == "windows"]

    assert (len(found), len(asked)) == (reasons, probes)
