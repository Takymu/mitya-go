import json
from dataclasses import replace
from pathlib import Path

import pytest

from planner.kernel.api import Nodes
from planner.kernel.evaluation import Evaluation, Metric, Violation
from planner.kernel.messages import message
from planner.kernel.records import DayState, EngineerState, Point, Route, Visit
from planner.kernel.runtime.loader import Contribution, Registry
from planner.kernel.runtime.validator import admit, cost, evaluate, with_plugins
from planner.kernel.vocabulary import (
    BreakRule,
    ExtraSpec,
    Instance,
    LegSpec,
    OrderSpec,
    PairSpec,
    RouteSpec,
    Search,
    SoftBound,
    Solution,
    TravelMatrix,
    Window,
    ZoneSpec,
)

from tests.kernel.fakes import FakeView, empty_day

TIME = ((0, 10, 20, 30), (10, 0, 15, 25), (20, 15, 0, 12), (30, 25, 12, 0))
DISTANCE = ((0, 5000, 9000, 14000), (5000, 0, 6000, 11000), (9000, 6000, 0, 4000), (14000, 11000, 4000, 0))
CAR = TravelMatrix(time_min=TIME, distance_m=DISTANCE)
NODES = Nodes(
    points=(Point(lat=0, lon=0),) * 4,
    order_node={"a": 1, "b": 2, "c": 3},
    start_node={"r1": 0, "r2": 0},
    travel={"car": CAR},
)
SHIFT = Window(start=480, end=1080)
FIXTURES = Path(__file__).parents[4] / "frontend" / "src" / "kernel" / "fixtures"


def order(order_id, node, service=30, **fields):
    return OrderSpec(id=order_id, node=node, service_min=service, **fields)


def route(route_id="r1", **fields):
    return RouteSpec(id=route_id, mode="car", **{"start_node": 0, "window": SHIFT, **fields})


def instance(orders, routes=(), **fields):
    return Instance(
        id="i",
        travel={"car": CAR},
        orders=tuple(orders),
        routes=tuple(routes) or (route(),),
        search=Search(time_limit_s=1, no_improve_s=1, seed=0),
        **fields,
    )


def day(at=0, **engineers):
    return DayState(day_id="day", at=at, basis=0, pool=(), engineers=engineers, at_s=at * 60)


DONE = Visit("a", 480, 490, 490, 520, 10, 5000, frozen=True)
AFTER_DONE = day(at=600, r1=EngineerState(engineer_id="r1", free_at=600, done=(DONE,), load_min=40, distance_m=5000))


def keys(evaluation):
    return [(item.message.key, dict(item.message.params)) for item in evaluation.violations]


def test_route_travels_waits_for_the_order_window_and_serves_in_sequence():
    orders = (order("a", 1, window=Window(start=540, end=600)), order("b", 2, service=45))

    evaluation = evaluate({"r1": ("a", "b")}, instance(orders), NODES, empty_day())

    assert evaluation.routes["r1"] == Route(
        engineer_id="r1",
        visits=(
            Visit("a", depart=480, arrive=490, start=540, finish=570, travel_min=10, travel_m=5000),
            Visit("b", depart=570, arrive=585, start=585, finish=630, travel_min=15, travel_m=6000),
        ),
        end=630,
        distance_m=11000,
        travel_min=25,
        work_min=75,
        wait_min=50,
    )
    assert evaluation.violations == ()
    assert evaluation.unassigned == ()


def test_route_starts_not_before_free_at_and_a_new_engineer_not_before_the_moment_of_the_day():
    state = day(at=600, r1=EngineerState(engineer_id="r1", free_at=500))
    plan = instance((order("a", 1), order("b", 2)), (route("r1"), route("r2")))

    evaluation = evaluate({"r1": ("a",), "r2": ("b",)}, plan, NODES, state)

    assert evaluation.routes["r1"].visits == (Visit("a", 500, 510, 510, 540, 10, 5000),)
    assert evaluation.routes["r2"].visits == (Visit("b", 600, 620, 620, 650, 20, 9000),)


def test_extra_minutes_lengthen_service_on_that_route_only():
    extra = (ExtraSpec(route="r1", order="a", minutes=15), ExtraSpec(route="r2", order="b", minutes=50))
    plan = instance((order("a", 1), order("b", 2)), extra=extra)

    evaluation = evaluate({"r1": ("a", "b")}, plan, NODES, empty_day())

    assert [(visit.start, visit.finish) for visit in evaluation.routes["r1"].visits] == [(490, 535), (550, 580)]


def test_start_after_the_order_window_is_a_violation_with_the_late_minutes():
    plan = instance((order("a", 1, window=Window(start=480, end=485)),))

    evaluation = evaluate({"r1": ("a",)}, plan, NODES, empty_day())

    assert keys(evaluation) == [("kernel.violation.order-window", {"order_id": "a", "start": 490, "late_min": 5})]
    assert evaluation.violations[0].engineer_id == "r1"


def test_work_finishing_after_the_route_window_is_a_violation_with_the_overrun():
    plan = instance((order("a", 1), order("b", 2, service=45)), (route(window=Window(start=480, end=540)),))

    evaluation = evaluate({"r1": ("a", "b")}, plan, NODES, empty_day())

    assert keys(evaluation) == [
        ("kernel.violation.route-window", {"engineer_id": "r1", "order_id": "b", "over_min": 40}),
    ]


def test_break_sits_in_the_waiting_before_an_order_window():
    rule = BreakRule(earliest=500, latest=560, minutes=30)
    plan = instance((order("a", 1, window=Window(start=600, end=700)),), (route(break_rule=rule),))

    planned = evaluate({"r1": ("a",)}, plan, NODES, empty_day()).routes["r1"]

    assert planned.break_span == (500, 530)
    assert planned.visits == (Visit("a", 480, 490, 600, 630, 10, 5000),)
    assert (planned.end, planned.wait_min) == (630, 80)


def test_break_on_equal_route_end_goes_first_and_the_engineer_leaves_after_it():
    plan = instance((order("a", 1),), (route(break_rule=BreakRule(earliest=480, latest=600, minutes=30)),))

    planned = evaluate({"r1": ("a",)}, plan, NODES, empty_day()).routes["r1"]

    assert planned.break_span == (480, 510)
    assert planned.visits == (Visit("a", 510, 520, 520, 550, 10, 5000),)
    assert (planned.end, planned.wait_min) == (550, 0)


def test_break_after_the_last_visit_when_that_ends_the_route_sooner():
    plan = instance((order("a", 1),), (route(break_rule=BreakRule(earliest=600, latest=700, minutes=30)),))

    planned = evaluate({"r1": ("a",)}, plan, NODES, empty_day()).routes["r1"]

    assert planned.break_span == (600, 630)
    assert planned.visits == (Visit("a", 480, 490, 490, 520, 10, 5000),)
    assert planned.end == 630


def test_break_that_fits_nowhere_is_a_violation_and_the_route_keeps_its_times():
    rule = BreakRule(earliest=480, latest=500, minutes=30)
    plan = instance((order("a", 1, window=Window(start=490, end=495)),), (route(break_rule=rule),))

    evaluation = evaluate({"r1": ("a",)}, plan, NODES, empty_day())

    assert keys(evaluation) == [("kernel.violation.break", {"engineer_id": "r1", "earliest": 480, "latest": 500})]
    assert evaluation.routes["r1"].visits == (Visit("a", 480, 490, 490, 520, 10, 5000),)
    assert evaluation.routes["r1"].break_span is None


def test_no_break_for_an_empty_route_a_passed_break_window_or_a_break_already_taken():
    rule = BreakRule(earliest=400, latest=700, minutes=30)
    passed = route("r2", break_rule=BreakRule(earliest=400, latest=450, minutes=30))
    state = day(r1=EngineerState(engineer_id="r1", free_at=480, break_span=(450, 480)))
    plan = instance((order("a", 1), order("b", 2)), (route(break_rule=rule), passed, route("r3", break_rule=rule)))

    evaluation = evaluate({"r1": ("a",), "r2": ("b",), "r3": ()}, plan, NODES, state)

    assert evaluation.violations == ()
    assert [evaluation.routes[r].break_span for r in ("r1", "r2", "r3")] == [(450, 480), None, None]
    assert evaluation.routes["r1"].visits == (Visit("a", 480, 490, 490, 520, 10, 5000),)


def test_demand_beyond_the_capacity_remainder_is_a_violation_from_the_order_that_overflows():
    orders = (order("a", 1, demand={"modem": 1}), order("b", 2, demand={"modem": 1, "cable": 2}))
    plan = instance(orders, (route(capacity={"modem": 1, "cable": 2}),))

    evaluation = evaluate({"r1": ("a", "b")}, plan, NODES, empty_day())

    assert keys(evaluation) == [
        ("kernel.violation.capacity", {"order_id": "b", "engineer_id": "r1", "kind": "modem", "need": 2, "have": 1}),
    ]


def test_route_longer_than_its_range_is_a_violation():
    plan = instance((order("a", 1), order("b", 2)), (route(max_distance_m=10000),))

    evaluation = evaluate({"r1": ("a", "b")}, plan, NODES, empty_day())

    assert keys(evaluation) == [("kernel.violation.range", {"engineer_id": "r1", "distance_m": 11000, "max_m": 10000})]


def test_forbidden_pair_on_one_route_is_a_violation():
    plan = instance((order("a", 1), order("b", 2), order("c", 3)), forbidden_pairs=(("a", "c"), ("b", "x")))

    evaluation = evaluate({"r1": ("a", "b", "c")}, plan, NODES, empty_day())

    assert keys(evaluation) == [
        ("kernel.violation.forbidden-pairs", {"engineer_id": "r1", "first": "a", "second": "c"})
    ]


def test_route_that_does_not_open_with_its_first_visit_is_a_violation_and_an_empty_route_is_not():
    plan = instance((order("a", 1), order("b", 2)), (route(first_visit="b"), route("r2", first_visit="a")))

    evaluation = evaluate({"r1": ("a", "b"), "r2": ()}, plan, NODES, empty_day())

    assert keys(evaluation) == [("kernel.violation.first-visit", {"engineer_id": "r1", "order_id": "b"})]


def test_order_on_an_engineer_it_does_not_allow_or_on_an_engineer_outside_the_instance_is_a_violation():
    plan = instance((order("a", 1, allowed=("r2",)), order("b", 2), order("c", 3, allowed=())))

    evaluation = evaluate({"r1": ("a", "c"), "r9": ("b",)}, plan, NODES, empty_day())

    assert keys(evaluation) == [
        ("kernel.violation.allowed", {"order_id": "a", "engineer_id": "r1"}),
        ("kernel.violation.allowed", {"order_id": "c", "engineer_id": "r1"}),
        ("kernel.violation.allowed", {"order_id": "b", "engineer_id": "r9"}),
    ]
    assert evaluation.routes["r9"] == Route(engineer_id="r9")


def test_order_outside_the_instance_is_an_unknown_order_and_the_route_skips_it():
    plan = instance((order("b", 2),))

    evaluation = evaluate({"r1": ("x", "b")}, plan, NODES, empty_day())

    assert keys(evaluation) == [("kernel.violation.unknown", {"order_id": "x"})]
    assert evaluation.routes["r1"].visits == (Visit("b", 480, 500, 500, 530, 20, 9000),)


def test_an_ordinary_order_on_two_routes_is_a_duplicate():
    plan = instance((order("a", 1), order("s", 2, sync_gap_min=60)), (route("r1"), route("r2")))

    evaluation = evaluate({"r1": ("a", "s"), "r2": ("s", "a")}, plan, NODES, empty_day())

    assert ("kernel.violation.duplicate", {"order_id": "a"}) in keys(evaluation)
    assert [key for key, params in keys(evaluation) if params.get("order_id") == "s"] == []


def test_frozen_visits_stay_as_they_are_and_the_rest_continues_from_free_at():
    plan = instance((order("b", 2),), (route(start_node=1),))

    evaluation = evaluate({"r1": ("a", "b")}, plan, NODES, AFTER_DONE)

    assert evaluation.routes["r1"] == Route(
        engineer_id="r1",
        visits=(DONE, Visit("b", 600, 615, 615, 645, 15, 6000)),
        end=645,
        distance_m=11000,
        travel_min=25,
        work_min=60,
    )
    assert evaluation.violations == ()


@pytest.mark.parametrize("active_route", [True, False])
@pytest.mark.parametrize("waiting_min", [0, 15])
def test_freezing_a_visit_keeps_lunch_out_of_customer_waiting(active_route, waiting_min):
    orders = (order("a", 1, window=Window(start=825 + waiting_min, end=900)),)
    spec = route(window=Window(start=770, end=1000), break_rule=BreakRule(earliest=780, latest=780, minutes=45))
    planned = evaluate({"r1": ("a",)}, instance(orders, (spec,)), NODES, empty_day()).routes["r1"]
    assert planned.wait_min == waiting_min
    frozen = replace(planned.visits[0], frozen=True)
    engineer = EngineerState("r1", free_at=frozen.finish, done=(frozen,), load_min=40, distance_m=5000,
                             break_span=planned.break_span)
    remaining = (route(start_node=1),) if active_route else (route("r2"),)

    evaluation = evaluate({"r1": ("a",)}, instance((), remaining), NODES, day(at=frozen.finish, r1=engineer))

    assert evaluation.routes["r1"].wait_min == waiting_min
    assert evaluation.routes["r1"].break_span == (780, 825)


def test_moving_or_dropping_a_frozen_visit_is_a_past_violation_and_the_visit_stays_where_it_was():
    plan = instance((order("b", 2),), (route(start_node=1), route("r2")))

    evaluation = evaluate({"r1": ("b",), "r2": ("a",)}, plan, NODES, AFTER_DONE)

    assert keys(evaluation) == [
        ("kernel.violation.past", {"engineer_id": "r1", "order_id": "a"}),
        ("kernel.violation.past", {"engineer_id": "r2", "order_id": "a"}),
    ]
    assert [visit.order_id for visit in evaluation.routes["r1"].visits] == ["a", "b"]
    assert evaluation.routes["r2"].visits == ()


def test_engineer_with_frozen_visits_but_no_route_keeps_them_and_reports_the_change():
    plan = instance((), (route(start_node=1),))

    evaluation = evaluate({}, plan, NODES, AFTER_DONE)

    assert keys(evaluation) == [("kernel.violation.past", {"engineer_id": "r1", "order_id": "a"})]
    assert evaluation.routes["r1"].visits == (DONE,)


def test_route_without_active_spec_ends_at_its_last_frozen_visit():
    last = Visit("b", 600, 615, 675, 690, 15, 6000, frozen=True)
    engineer = EngineerState("r1", free_at=690, done=(DONE, last), load_min=70, distance_m=11000, break_span=(630, 675))
    plan = instance((), (route("r2"),))

    evaluation = evaluate({"r1": ("a", "b")}, plan, NODES, day(at=700, r1=engineer))

    assert evaluation.routes["r1"].end == 690
    assert evaluation.routes["r1"].visits == (DONE, last)
    assert evaluation.routes["r1"].break_span == (630, 675)


def test_sync_visit_needs_both_crews_with_starts_within_the_gap():
    plan = instance((order("s", 1, sync_gap_min=10), order("b", 2)), (route("r1"), route("r2")))
    rule = [("kernel.violation.sync-visit", {"order_id": "s", "gap_min": 10})]

    together = evaluate({"r1": ("s",), "r2": ("s",)}, plan, NODES, empty_day())
    alone = evaluate({"r1": ("s",), "r2": ()}, plan, NODES, empty_day())
    apart = evaluate({"r1": ("s",), "r2": ("b", "s")}, plan, NODES, empty_day())

    assert keys(together) == []
    assert keys(alone) == rule
    assert keys(apart) == rule
    assert [visit.start for visit in apart.routes["r2"].visits] == [500, 545]


def test_orders_of_the_instance_and_the_pool_outside_every_route_are_unassigned():
    state = DayState(day_id="day", at=0, basis=0, pool=("b", "z", "c"), engineers={}, at_s=0)
    plan = instance((order("a", 1), order("b", 2), order("c", 3)))

    evaluation = evaluate({"r1": ("a",)}, plan, NODES, state)

    assert evaluation.unassigned == ("b", "c", "z")


def test_cost_sums_drop_pair_fixed_and_meter_prices_by_tier():
    orders = (
        order("a", 1, drop={"cover": 1000}),
        order("b", 2, drop={"cover": 1000}),
        order("c", 3, drop={"cover": 500}, allowed=()),
    )
    pairs = (PairSpec(route="r1", order="a", price={"main": 7}), PairSpec(route="r2", order="a", price={"main": 99}))
    fixed = {"main": 100000}
    plan = instance(
        orders, (route(fixed=fixed), route("r2", fixed=fixed)), tiers=("cover", "main"), pairs=pairs, per_m={"main": 1}
    )

    evaluation = evaluate({"r1": ("a",), "r2": ()}, plan, NODES, empty_day())

    assert evaluation.cost == {"cover": 1000, "main": 105007}


def test_cost_adds_leg_prices_of_the_route_mode_and_each_return_to_a_left_zone():
    leg = ((0, 1, 2, 3), (1, 0, 4, 5), (2, 4, 0, 6), (3, 5, 6, 0))
    legs = (
        LegSpec(tier="main", matrix=leg),
        LegSpec(tier="main", matrix=leg, mode="car"),
        LegSpec(tier="main", matrix=((100,) * 4,) * 4, mode="bike"),
    )
    plan = instance(
        (order("a", 1), order("b", 2), order("c", 3)),
        legs=legs,
        zone_return=ZoneSpec(zone_of_node=(0, 1, 2, 1), price={"main": 50}),
    )

    evaluation = evaluate({"r1": ("a", "b", "c")}, plan, NODES, empty_day())

    assert evaluation.cost == {"main": 72}


def test_cost_adds_route_minutes_with_waiting_and_minutes_past_soft_bounds():
    orders = (
        order("a", 1, window=Window(start=540, end=600), soft_lower=SoftBound(at=560, tier="main", per_min=1)),
        order("b", 2, service=45, soft_upper=SoftBound(at=570, tier="main", per_min=5)),
    )
    plan = instance(orders, (route(per_min={"main": 2}, soft_end=SoftBound(at=600, tier="main", per_min=3)),))

    evaluation = evaluate({"r1": ("a", "b")}, plan, NODES, empty_day())

    assert evaluation.cost == {"main": 300 + 20 + 75 + 90}


def test_cost_adds_load_spread_from_the_heaviest_final_to_the_lightest_initial_load_of_used_routes():
    routes = (route(initial_load_min=100), route("r2", initial_load_min=30), route("r3"))
    plan = instance((order("a", 1), order("b", 2)), routes, load_spread={"main": 2})

    evaluation = evaluate({"r1": ("a",), "r2": ("b",), "r3": ()}, plan, NODES, empty_day())

    assert evaluation.cost == {"main": 2 * (140 - 30)}


def test_cost_counts_only_visits_that_are_not_frozen():
    plan = instance((order("b", 2),), (route(start_node=1, fixed={"main": 1000}),), per_m={"main": 1})
    resumed = Route(engineer_id="r1", visits=(DONE, Visit("b", 600, 615, 615, 645, 15, 6000)))

    assert cost({"r1": resumed}, plan, NODES) == {"main": 1000 + 6000}
    assert cost({"r1": Route(engineer_id="r1", visits=(DONE,))}, plan, NODES) == {"main": 0}


def test_base_metrics_count_placed_orders_used_engineers_distance_and_travel_time_with_frozen_visits():
    plan = instance((order("b", 2), order("c", 3)), (route(start_node=1), route("r2")))

    evaluation = evaluate({"r1": ("a", "b"), "r2": ()}, plan, NODES, AFTER_DONE)

    assert [(m.key, m.value, m.label.key, m.better, m.unit) for m in evaluation.metrics] == [
        ("kernel.placed", 2, "kernel.metric.placed", "higher", "count"),
        ("kernel.engineers", 1, "kernel.metric.engineers", "lower", "count"),
        ("kernel.distance", 11000, "kernel.metric.distance", "lower", "m"),
        ("kernel.distance.spent", 5000, "kernel.metric.distance-spent", None, "m"),
        ("kernel.distance.left", 6000, "kernel.metric.distance-remaining", "lower", "m"),
        ("kernel.time", 25, "kernel.metric.time", "lower", "min"),
        ("kernel.time.spent", 10, "kernel.metric.time-spent", None, "min"),
        ("kernel.time.left", 15, "kernel.metric.time-remaining", "lower", "min"),
    ]


def test_plan_totals_include_spent_road():
    plan = instance((order("b", 2),), (route(start_node=1), route("r2")))
    cut_after_done = EngineerState("r1", free_at=600, done=(DONE,), load_min=10 + 30 + 7, distance_m=5000 + 3000)
    cut_only = EngineerState("r2", free_at=600, load_min=4, distance_m=1500)

    evaluation = evaluate({"r1": ("a", "b"), "r2": ()}, plan, NODES, day(at=600, r1=cut_after_done, r2=cut_only))

    totals = {m.key: m.value for m in evaluation.metrics}
    assert sum(route.distance_m for route in evaluation.routes.values()) == 11000
    assert totals["kernel.distance"] == 11000 + 3000 + 1500
    assert (totals["kernel.distance.spent"], totals["kernel.distance.left"]) == (9500, 6000)
    assert sum(route.travel_min for route in evaluation.routes.values()) == 25
    assert totals["kernel.time"] == 25 + 7 + 4
    assert (totals["kernel.time.spent"], totals["kernel.time.left"]) == (21, 15)


def test_a_trip_under_way_is_spent_only_up_to_the_moment_of_the_state():
    plan = instance((order("b", 2),), (route(start_node=1),))
    under_way = Visit("a", 540, 570, 570, 600, 30, 9000, frozen=True)
    state = day(at=550, r1=EngineerState("r1", free_at=600, done=(under_way,), load_min=60, distance_m=9000))

    evaluation = evaluate({"r1": ("a", "b")}, plan, NODES, state)

    totals = {m.key: m.value for m in evaluation.metrics}
    assert (totals["kernel.time"], totals["kernel.time.spent"], totals["kernel.time.left"]) == (45, 10, 35)
    assert (totals["kernel.distance"], totals["kernel.distance.spent"]) == (15000, 3000)
    assert totals["kernel.distance.left"] == 12000


@pytest.mark.parametrize("at,spent_min", [(770, 0), (779, 9), (780, 10), (800, 10), (825, 10), (835, 20), (855, 40), (900, 40)])
def test_spent_travel_pauses_during_lunch(at, spent_min):
    frozen = Visit("a", 770, 855, 855, 885, 40, 40000, frozen=True)
    engineer = EngineerState("r1", free_at=885, done=(frozen,), load_min=70, distance_m=40000, break_span=(780, 825))

    evaluation = evaluate({"r1": ("a",)}, instance((), (route(start_node=1),)), NODES, day(at=at, r1=engineer))

    totals = {metric.key: metric.value for metric in evaluation.metrics}
    assert totals["kernel.time.spent"] == spent_min
    assert totals["kernel.distance.spent"] == spent_min * 1000
    assert totals["kernel.time.left"] == 40 - spent_min
    assert totals["kernel.distance.left"] == (40 - spent_min) * 1000


def test_view_examples_of_a_plan_computed_at_minute_zero_have_nothing_spent():
    tree = json.loads((FIXTURES / "plan-tree.json").read_text(encoding="utf-8"))
    compare = json.loads((FIXTURES / "compare-view.json").read_text(encoding="utf-8"))
    rows = {row["plan"]["id"]: row for folder in tree["folders"] for node in folder["days"] for row in node["plans"]}
    in_tree = {metric["key"]: metric["value"] for metric in rows["p-0101"]["metrics"]}
    in_compare = {metric["key"]: metric["a"] for metric in compare["metrics"]}
    keys = ("kernel.distance.spent", "kernel.time.spent", "kernel.distance.left", "kernel.time.left")

    assert rows["p-0101"]["plan"]["planned_from"] == 0 and compare["a"]["id"] == "p-0101"
    assert [in_tree[key] for key in keys] == [in_compare[key] for key in keys] == [0, 0, 53574, 107]


def test_only_recomputes_the_named_routes_and_takes_the_rest_with_their_violations_from_previous():
    plan = instance((order("a", 1), order("b", 2, allowed=("r1",)), order("c", 3)), (route("r1"), route("r2")))
    previous = evaluate({"r1": ("a",), "r2": ("b",)}, plan, NODES, empty_day())

    evaluation = evaluate({"r1": ("a", "c"), "r2": ("c",)}, plan, NODES, empty_day(), only={"r1"}, previous=previous)

    assert evaluation.routes["r2"] is previous.routes["r2"]
    assert [visit.order_id for visit in evaluation.routes["r1"].visits] == ["a", "c"]
    assert keys(evaluation) == [("kernel.violation.allowed", {"order_id": "b", "engineer_id": "r2"})]
    assert evaluation.unassigned == ()


def test_admit_gives_the_engine_routes_or_the_reason_they_do_not_fit_the_instance():
    plan = instance((order("a", 1), order("b", 2)))

    assert admit(Solution(instance_id="i", routes={"r1": ("b", "a")}), plan) == {"r1": ("b", "a")}
    assert admit(Solution(instance_id="i", routes={"r1": ("a", "a")}), plan).key == "kernel.solution.duplicate"


def test_with_plugins_adds_checks_and_metrics_in_config_order_each_with_its_own_view():
    def check(evaluation, view):
        return [
            Violation(message(view.settings["id"], "late"), order_id=order_id) for order_id in evaluation.unassigned
        ]

    def metric(evaluation, view):
        return [
            Metric(f"{view.settings['id']}.count", len(evaluation.unassigned), message(view.settings["id"], "count"))
        ]

    def given(plugin_id, point, value):
        return Contribution(plugin_id=plugin_id, point=point, key="", name=plugin_id, value=value)

    registry = Registry(
        plugins=("p1", "p2"),
        statuses={},
        points={
            "checks": (given("p1", "checks", check),),
            "metrics": (given("p2", "metrics", metric), given("p1", "metrics", metric)),
        },
        hooks={},
        capabilities={},
        supports={},
        models={},
        settings={},
    )
    base = Violation(message("kernel", "violation.unknown", order_id="x"))
    evaluation = Evaluation(routes={}, violations=(base,), unassigned=("a", "b"))

    result = with_plugins(evaluation, registry, lambda plugin_id: FakeView(settings={"id": plugin_id}))

    assert result.violations == (
        base,
        Violation(message("p1", "late"), order_id="a"),
        Violation(message("p1", "late"), order_id="b"),
    )
    assert [(item.key, item.value) for item in result.metrics] == [("p2.count", 2), ("p1.count", 2)]
    assert result.unassigned == ("a", "b")


def test_a_route_late_anyway_gets_the_break_violation_and_no_break_as_in_the_stage_one_validator():
    rule = BreakRule(earliest=700, latest=800, minutes=30)
    plan = instance((order("a", 1, window=Window(start=480, end=485)),), (route(break_rule=rule),))

    evaluation = evaluate({"r1": ("a",)}, plan, NODES, empty_day())

    assert keys(evaluation) == [
        ("kernel.violation.order-window", {"order_id": "a", "start": 490, "late_min": 5}),
        ("kernel.violation.break", {"engineer_id": "r1", "earliest": 700, "latest": 800}),
    ]
    assert evaluation.routes["r1"].visits == (Visit("a", 480, 490, 490, 520, 10, 5000),)
    assert (evaluation.routes["r1"].break_span, evaluation.routes["r1"].end) == (None, 520)


def test_kept_routes_with_orders_that_left_the_instance_are_recomputed():
    plan = instance((order("a", 1), order("b", 2), order("c", 3)), (route("r1"), route("r2")))
    previous = evaluate({"r1": ("a",), "r2": ("b",)}, plan, NODES, empty_day())
    without_b = instance((order("a", 1), order("c", 3)), (route("r1"), route("r2")))

    evaluation = evaluate({"r1": ("a", "c"), "r2": ()}, without_b, NODES, empty_day(), only={"r1"}, previous=previous)

    assert evaluation.routes["r2"].visits == ()


def test_kept_routes_carry_only_kernel_violations_from_previous():
    plan = instance((order("a", 1), order("b", 2)), (route("r1"), route("r2")))
    plugin = Violation(message("p1", "long"), engineer_id="r2")
    previous = evaluate({"r1": ("a",), "r2": ("b",)}, plan, NODES, empty_day())
    checked = Evaluation(routes=previous.routes, violations=(plugin,))

    evaluation = evaluate({"r1": ("a",), "r2": ("b",)}, plan, NODES, empty_day(), only={"r1"}, previous=checked)

    assert evaluation.violations == ()


def test_a_sync_order_twice_on_one_route_is_a_violation():
    plan = instance((order("s", 1, sync_gap_min=60),), (route("r1"), route("r2")))

    evaluation = evaluate({"r1": ("s", "s")}, plan, NODES, empty_day())

    assert keys(evaluation) == [("kernel.violation.sync-visit", {"order_id": "s", "gap_min": 60})]
