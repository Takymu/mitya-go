import threading
import time

import pytest

from planner.kernel.manifest import validate_manifest
from planner.kernel.runtime import loader
from planner.kernel.settings import KernelSettings
from planner.kernel.vocabulary import (
    BreakRule,
    Instance,
    LegSpec,
    OrderSpec,
    PairSpec,
    RouteSpec,
    Search,
    SoftBound,
    TravelMatrix,
    Window,
    solution_problem,
)
from planner.plugins import engine_ortools
from planner.plugins.engine_ortools import OrToolsEngine
from tests.kernel.fakes import FakeView

SEARCH = Search(time_limit_s=5, no_improve_s=1, seed=0)
VIEW = FakeView(kernel=KernelSettings(time_limit_s=5, no_improve_s=1))


def line(*positions):
    """Узлы на прямой: минута и километр на единицу расстояния."""
    time = tuple(tuple(abs(a - b) for b in positions) for a in positions)
    return TravelMatrix(time_min=time, distance_m=tuple(tuple(1000 * value for value in row) for row in time))


def toy(positions, orders, routes, **fields):
    travel = {"car": line(*positions)}
    return Instance(id="toy", travel=travel, orders=tuple(orders), routes=tuple(routes), search=SEARCH, **fields)


def order(id, node, **fields):
    return OrderSpec(**{"id": id, "node": node, "service_min": 10, "drop": {"main": 1_000_000}, **fields})


def route(id, start_node=0, **fields):
    return RouteSpec(id=id, mode="car", start_node=start_node, **fields)


def solve(instance, view=VIEW, progress=None):
    solution = OrToolsEngine().solve(instance, progress or (lambda _: None), view)
    assert solution_problem(solution, instance) is None
    return {key: value for key, value in solution.routes.items() if value}


def test_manifest_is_valid_and_the_loader_enables_the_engine(tmp_path):
    registry = loader.load(("engine-ortools",), None, tmp_path / "data", tmp_path / "cache")

    assert validate_manifest(engine_ortools.MANIFEST) == ()
    assert registry.statuses["engine-ortools"].enabled
    assert registry.supports["engine-ortools"].limits.total == 2**62
    assert registry.supports["engine-ortools"].features == {
        "order-window", "route-window", "allowed", "capacity", "drop-price", "pair-price", "leg-price",
        "distance-price", "fixed-price", "soft-start-upper", "soft-route-end", "break", "load-spread",
        "first-visit", "initial-solution",
    }


def test_an_instance_without_orders_gives_empty_routes():
    assert solve(toy([0], [], [route("e1")])) == {}


@pytest.mark.slow
def test_distance_price_orders_the_route_along_the_line():
    instance = toy([0, 5, 2], [order("o1", 1), order("o2", 2)], [route("e1")], per_m={"main": 1})

    assert solve(instance) == {"e1": ("o2", "o1")}


@pytest.mark.slow
def test_order_window_sends_the_engineer_to_the_urgent_order_first():
    orders = [order("o1", 1, window=Window(start=30, end=60)), order("o2", 2, window=Window(start=0, end=20))]

    assert solve(toy([0, 2, 5], orders, [route("e1")], per_m={"main": 1})) == {"e1": ("o2", "o1")}


@pytest.mark.slow
def test_route_window_keeps_only_the_dearer_order_that_fits():
    orders = [order("o1", 1), order("o2", 2, drop={"main": 2_000_000})]
    routes = [route("e1", window=Window(start=0, end=20))]

    assert solve(toy([0, 2, 5], orders, routes, per_m={"main": 1})) == {"e1": ("o2",)}


@pytest.mark.slow
def test_allowed_gives_the_order_to_the_farther_engineer():
    instance = toy([0, 10, 9], [order("o1", 2, allowed=("e1",))], [route("e1"), route("e2", 1)], per_m={"main": 1})

    assert solve(instance) == {"e1": ("o1",)}


@pytest.mark.slow
def test_capacity_splits_two_orders_between_engineers():
    orders = [order("o1", 2, demand={"ont": 1}), order("o2", 3, demand={"ont": 1})]
    routes = [route("e1", capacity={"ont": 1}), route("e2", 1, capacity={"ont": 1})]

    assert solve(toy([0, 50, 2, 3], orders, routes, per_m={"main": 1})) == {"e1": ("o1",), "e2": ("o2",)}


@pytest.mark.slow
def test_a_cheap_order_is_dropped_and_an_order_without_drop_price_is_placed():
    orders = [order("o1", 1, drop={"main": 5}), order("o2", 2, drop={})]

    assert solve(toy([0, -100, 100], orders, [route("e1")], per_m={"main": 1})) == {"e1": ("o2",)}


@pytest.mark.slow
def test_pair_price_moves_the_order_to_the_other_engineer():
    pairs = (PairSpec(route="e1", order="o1", price={"main": 1000}),)

    assert solve(toy([0, 5], [order("o1", 1)], [route("e1"), route("e2")], pairs=pairs)) == {"e2": ("o1",)}


@pytest.mark.slow
def test_leg_price_forbids_the_short_first_leg():
    matrix = ((0, 1_000_000, 0), (0, 0, 0), (0, 0, 0))
    legs = (LegSpec(tier="main", matrix=matrix),)
    instance = toy([0, 2, 5], [order("o1", 1), order("o2", 2)], [route("e1")], per_m={"main": 1}, legs=legs)

    assert solve(instance) == {"e1": ("o2", "o1")}


@pytest.mark.slow
def test_fixed_price_gives_both_orders_to_one_engineer():
    routes = [route("e1", fixed={"main": 100_000}), route("e2", 1, fixed={"main": 100_000})]
    instance = toy([0, 11, 1, 9], [order("o1", 2), order("o2", 3)], routes, per_m={"main": 1})

    assert solve(instance) == {"e1": ("o1", "o2")}


@pytest.mark.slow
def test_soft_start_upper_sends_the_engineer_to_the_late_order_first():
    late = SoftBound(at=5, tier="main", per_min=10_000)
    instance = toy([0, 2, 5], [order("o1", 1), order("o2", 2, soft_upper=late)], [route("e1")], per_m={"main": 1})

    assert solve(instance) == {"e1": ("o2", "o1")}


@pytest.mark.slow
def test_soft_route_end_splits_the_orders_between_engineers():
    end = SoftBound(at=15, tier="main", per_min=10_000)
    routes = [route("e1", soft_end=end), route("e2", soft_end=end)]

    found = solve(toy([0, 2, 3], [order("o1", 1), order("o2", 2)], routes, per_m={"main": 1}))

    assert sorted(found.values()) == [("o1",), ("o2",)]


@pytest.mark.slow
def test_load_spread_splits_the_orders_between_engineers():
    instance = toy(
        [0, 5], [order("o1", 1), order("o2", 1)], [route("e1"), route("e2")],
        per_m={"main": 1}, load_spread={"main": 10_000},
    )

    assert sorted(solve(instance).values()) == [("o1",), ("o2",)]


@pytest.mark.slow
def test_break_leaves_no_room_for_the_early_order():
    orders = [order("o1", 1, window=Window(start=0, end=20)), order("o2", 2, drop={"main": 2_000_000})]
    lunch = BreakRule(earliest=10, latest=10, minutes=60)
    routes = [route("e1", window=Window(start=0, end=200), break_rule=lunch)]

    assert solve(toy([0, 2, 5], orders, routes, per_m={"main": 1})) == {"e1": ("o2",)}


@pytest.mark.slow
def test_first_visit_opens_the_route():
    routes = [route("e1", first_visit="o2")]

    assert solve(toy([0, 2, 5], [order("o1", 1), order("o2", 2)], routes, per_m={"main": 1})) == {"e1": ("o2", "o1")}


@pytest.mark.slow
def test_the_search_starts_from_the_initial_solution_and_reports_only_improvements():
    initial = {"e1": ("o2", "o1", "o3")}
    orders = [order("o1", 1), order("o2", 2), order("o3", 3)]
    instance = toy([0, 2, 5, 9], orders, [route("e1")], per_m={"main": 1}, initial=initial)
    seen = []

    found = solve(instance, progress=seen.append)

    assert seen[0].routes == initial and found == {"e1": ("o1", "o2", "o3")}
    assert all(solution_problem(solution, instance) is None for solution in seen)
    assert [solution.cost for solution in seen] == sorted({solution.cost for solution in seen}, reverse=True)


@pytest.mark.slow
def test_cancel_stops_the_search_at_the_first_solution():
    view = FakeView(kernel=KernelSettings(time_limit_s=30, no_improve_s=30), cancel=threading.Event())
    view.cancel.set()
    started = time.monotonic()

    found = solve(toy([0, 2, 5], [order("o1", 1), order("o2", 2)], [route("e1")]), view)

    assert time.monotonic() - started < 2 and sorted(found["e1"]) == ["o1", "o2"]


@pytest.mark.slow
def test_the_time_limit_comes_from_the_kernel_settings():
    view = FakeView(kernel=KernelSettings(time_limit_s=1, no_improve_s=600))
    started = time.monotonic()

    solve(toy([0, 2, 5], [order("o1", 1), order("o2", 2)], [route("e1")]), view)

    assert time.monotonic() - started < 2


@pytest.mark.slow
def test_the_top_rank_order_wins_over_two_lower_rank_orders():
    orders = [
        order("o1", 1, rank=0, drop={"main": 5_000_000}),
        order("o2", 2, rank=1),
        order("o3", 3, rank=1),
    ]
    routes = [route("e1", window=Window(start=0, end=30))]

    assert solve(toy([0, 10, -5, -6], orders, routes, per_m={"main": 1})) == {"e1": ("o1",)}


@pytest.mark.slow
def test_an_unreachable_order_without_drop_price_fails_the_engine_with_a_reason():
    orders = [order("o0", 1, drop={}, window=Window(start=0, end=1)), order("o1", 2)]

    with pytest.raises(ValueError) as failure:
        OrToolsEngine().solve(toy([0, 2, 1], orders, [route("e1")]), lambda _: None, VIEW)

    assert failure.value.args[0].key == "engine-ortools.no-solution"


@pytest.mark.slow
def test_a_route_without_window_ends_within_the_day():
    orders = [order("o1", 1, service_min=1000), order("o2", 2, service_min=1000)]

    assert len(solve(toy([0, 1, 2], orders, [route("e1")]))["e1"]) == 1


@pytest.mark.slow
def test_pair_prices_on_many_routes_leave_the_budget_to_the_search():
    view = FakeView(kernel=KernelSettings(time_limit_s=1, no_improve_s=1))
    orders = [order(f"o{node}", node) for node in range(1, 601)]
    routes = [route(f"e{number}") for number in range(100)]
    pairs = tuple(
        PairSpec(route=spec.id, order=f"o{node}", price={"main": 7}) for spec in routes[1:] for node in range(1, 6)
    )

    found = solve(toy(list(range(601)), orders, routes, per_m={"main": 1}, pairs=pairs), view)

    assert sum(map(len, found.values())) == 600


@pytest.mark.slow
def test_the_cost_of_a_paired_order_counts_once():
    pairs = (PairSpec(route="e1", order="o1", price={"main": 1000}),)
    instance = toy([0, 5], [order("o1", 1)], [route("e1")], pairs=pairs)

    assert OrToolsEngine().solve(instance, lambda _: None, VIEW).cost == 1000


@pytest.mark.slow
def test_an_urgent_order_keeps_the_initial_solution_as_the_start():
    initial = {"e1": ("o2", "o1")}
    orders = [order("o0", 3, rank=0), order("o1", 1, rank=1), order("o2", 2, rank=1)]
    instance = toy([0, 2, 5, 9], orders, [route("e1")], per_m={"main": 1}, initial=initial)
    seen = []

    solve(instance, progress=seen.append)

    assert seen[0].routes == initial


@pytest.mark.slow
def test_positive_pair_prices_on_every_route_keep_partial_coverage_and_exact_cost():
    view = FakeView(kernel=KernelSettings(time_limit_s=1, no_improve_s=1))
    orders = [order(f"o{node}", node) for node in range(1, 4)]
    routes = [
        route("e1", window=Window(start=0, end=15), fixed={"main": 100}),
        route("e2", window=Window(start=0, end=15), fixed={"main": 200}),
    ]
    pairs = tuple(
        PairSpec(route=engineer, order=order_id, price={"main": price})
        for engineer, prices in (("e1", (7, 70, 700)), ("e2", (70, 7, 700)))
        for order_id, price in zip(("o1", "o2", "o3"), prices)
    )
    instance = toy([0, 1, 2, 3], orders, routes, pairs=pairs, per_m={"main": 1})

    solution = OrToolsEngine().solve(instance, lambda _: None, view)

    assert solution_problem(solution, instance) is None
    assert solution.routes == {"e1": ("o1",), "e2": ("o2",)}
    assert solution.cost == 1_000_000 + 3_000 + 100 + 200 + 7 + 7
