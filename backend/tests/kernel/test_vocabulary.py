import json

import pytest
from pydantic import ValidationError

from planner.kernel.vocabulary import (
    MAX_SOLUTION_BYTES,
    BreakRule,
    ExtraSpec,
    Instance,
    LegSpec,
    Limits,
    OrderSpec,
    PairSpec,
    RouteSpec,
    Search,
    SoftBound,
    Supports,
    TravelMatrix,
    Window,
    ZoneSpec,
    cost_bound,
    exceeded_limit,
    incompatibility,
    merge_soft_bounds,
    read_solution,
    tier_costs,
    write_instance,
)

RUST = Supports(
    features=frozenset({
        "order-window", "route-window", "allowed", "capacity", "drop-price", "leg-price", "distance-price",
        "fixed-price", "soft-start-upper", "break", "load-spread", "zone-return", "initial-solution",
    }),
    limits=Limits(
        routes=256, orders=1000, nodes=1000, kinds=4, zones=64, price=10**6,
        prices={"drop-price": 10**12, "pair-price": 2**40, "leg-price": 10**9},
    ),
)
TIERS = ("emergency", "main")


def square(size: int, value: int = 0) -> tuple[tuple[int, ...], ...]:
    return tuple(tuple(0 if row == column else value for column in range(size)) for row in range(size))


def make_instance(routes: int = 2, orders: int = 2, **fields) -> Instance:
    nodes = orders + routes
    return Instance(
        id="demo-1",
        tiers=TIERS,
        travel={"car": TravelMatrix(time_min=square(nodes, 10), distance_m=square(nodes, 5000))},
        orders=tuple(
            OrderSpec(id=f"o{number}", node=number, service_min=30, allowed=("e0",) if number == 0 else None)
            for number in range(orders)
        ),
        routes=tuple(RouteSpec(id=f"e{number}", mode="car", start_node=orders + number) for number in range(routes)),
        search=Search(time_limit_s=5, no_improve_s=2, seed=1),
        **fields,
    )


def full_instance() -> Instance:
    return Instance(
        id="demo-1",
        tiers=TIERS,
        travel={
            "car": TravelMatrix(time_min=square(4, 12), distance_m=square(4, 7000)),
            "foot": TravelMatrix(time_min=square(4, 60), distance_m=square(4, 4000)),
        },
        orders=(
            OrderSpec(
                id="o0", node=0, service_min=30, window=Window(start=600, end=720), allowed=("e0",),
                demand={"router": 1}, drop={"emergency": 5, "main": 2},
                soft_lower=SoftBound(at=610, tier="main", per_min=1),
                soft_upper=SoftBound(at=600, tier="emergency", per_min=50),
            ),
            OrderSpec(id="o1", node=1, service_min=20, sync_gap_min=0, rank=1),
        ),
        routes=(
            RouteSpec(
                id="e0", mode="car", start_node=2, window=Window(start=540, end=1080), capacity={"router": 2},
                max_distance_m=200_000, break_rule=BreakRule(earliest=780, latest=855, minutes=45),
                fixed={"main": 100_000}, per_min={"main": 1}, soft_end=SoftBound(at=1080, tier="main", per_min=10),
                initial_load_min=60, first_visit="o0",
            ),
            RouteSpec(id="e1", mode="scooter", start_node=3),
        ),
        pairs=(PairSpec(route="e1", order="o1", price={"main": 3000}),),
        extra=(ExtraSpec(route="e1", order="o1", minutes=5),),
        forbidden_pairs=(("o0", "o1"),),
        legs=(LegSpec(tier="main", matrix=square(4, 7000)), LegSpec(tier="main", matrix=square(4, 30), mode="foot")),
        per_m={"main": 1},
        load_spread={"main": 300},
        zone_return=ZoneSpec(zone_of_node=(0, 1, 0, 0), price={"main": 500_000}),
        initial={"e0": ("o0",)},
        search=Search(time_limit_s=20, no_improve_s=6, seed=42),
    )


def test_instance_survives_json_round_trip():
    instance = full_instance()

    assert Instance.model_validate_json(instance.model_dump_json()) == instance


@pytest.mark.parametrize("instance", [full_instance(), make_instance()])
def test_engine_json_reads_back_into_the_same_instance(instance):
    assert Instance.model_validate_json(write_instance(instance)) == instance


def test_engine_json_omits_defaults_and_keeps_the_version():
    body = json.loads(write_instance(make_instance()))

    assert body["version"] == 1
    assert "pairs" not in body
    assert "window" not in body["orders"][0]


def test_engine_json_does_not_depend_on_dict_order():
    travel = full_instance().travel
    reordered = full_instance().model_copy(update={"travel": dict(reversed(travel.items()))})

    assert write_instance(reordered) == write_instance(full_instance())


def test_plugin_is_off_for_an_engine_without_its_features():
    uses = ["allowed", "first-visit", "soft-start-upper"]

    reason = incompatibility("emergency-dispatch", uses, "engine-external", RUST)

    assert reason.key == "kernel.engine.features"
    assert reason.params == {"plugin": "emergency-dispatch", "engine": "engine-external", "features": "first-visit"}


def test_plugin_fits_an_engine_that_supports_everything_it_uses():
    assert incompatibility("time-windows", ["order-window", "route-window"], "engine-external", RUST) is None


def test_instance_within_engine_limits_passes():
    assert exceeded_limit("engine-external", make_instance(), RUST) is None


@pytest.mark.parametrize(
    ("instance", "limit", "value"),
    [
        (make_instance(routes=257, orders=1), "routes", 257),
        (
            make_instance(orders=1).model_copy(update={"orders": (
                OrderSpec(id="o0", node=0, service_min=30, demand={f"kind{number}": 1 for number in range(5)}),
            )}),
            "kinds",
            5,
        ),
        (make_instance(zone_return=ZoneSpec(zone_of_node=tuple(range(65)), price={"main": 1})), "zones", 65),
    ],
)
def test_instance_over_an_engine_limit_names_the_limit(instance, limit, value):
    reason = exceeded_limit("engine-external", instance, RUST)

    assert reason.key == "kernel.engine.limit"
    assert (reason.params["limit"], reason.params["value"]) == (limit, value)


def priced_instance() -> Instance:
    return Instance(
        id="demo-1",
        tiers=TIERS,
        travel={"car": TravelMatrix(time_min=square(4, 10), distance_m=square(4, 5000))},
        orders=(
            OrderSpec(id="o0", node=0, service_min=30, drop={"emergency": 7, "main": 2}),
            OrderSpec(
                id="o1", node=1, service_min=30, drop={"main": 3}, sync_gap_min=0,
                soft_upper=SoftBound(at=600, tier="main", per_min=1),
            ),
        ),
        routes=(
            RouteSpec(id="e0", mode="car", start_node=2, fixed={"main": 100}),
            RouteSpec(id="e1", mode="car", start_node=3),
        ),
        per_m={"main": 1},
        search=Search(time_limit_s=5, no_improve_s=2, seed=1),
    )


def test_cost_bound_takes_every_term_at_its_largest():
    instance = priced_instance()

    assert cost_bound(instance, "emergency") == 7
    assert cost_bound(instance, "main") == 2 + 3 + 1 * 1440 * 2 + 100 + 1 * 5000 * 3
    assert cost_bound(instance) == cost_bound(instance, "emergency") + cost_bound(instance, "main")


def test_cost_bound_over_the_engine_total_names_the_total():
    ortools = Supports(features=frozenset(), limits=Limits(total=cost_bound(priced_instance()) - 1))

    reason = exceeded_limit("engine-ortools", priced_instance(), ortools)

    assert reason.key == "kernel.engine.limit"
    assert (reason.params["limit"], reason.params["value"]) == ("total", cost_bound(priced_instance()))


@pytest.mark.parametrize(
    ("instance", "feature", "value"),
    [
        (make_instance(load_spread={"main": 10**6 + 1}), "load-spread", 10**6 + 1),
        (make_instance(pairs=(PairSpec(route="e0", order="o0", price={"main": 2**40 + 1}),)), "pair-price", 2**40 + 1),
    ],
)
def test_price_over_its_cap_names_the_feature(instance, feature, value):
    reason = exceeded_limit("engine-external", instance, RUST)

    assert reason.key == "kernel.engine.price"
    assert (reason.params["feature"], reason.params["value"]) == (feature, value)


def test_feature_cap_replaces_the_default_price_cap():
    instance = make_instance(pairs=(PairSpec(route="e0", order="o0", price={"main": 2**40}),))

    assert exceeded_limit("engine-external", instance, RUST) is None


def test_soft_bound_of_a_higher_tier_wins():
    emergency = SoftBound(at=600, tier="emergency", per_min=50)
    reschedule = SoftBound(at=720, tier="main", per_min=5000)

    assert merge_soft_bounds([reschedule, emergency], "upper", TIERS) == emergency


def test_soft_bound_with_a_dearer_minute_wins_inside_a_tier():
    preferred = SoftBound(at=600, tier="main", per_min=1)
    reschedule = SoftBound(at=720, tier="main", per_min=5000)

    assert merge_soft_bounds([preferred, reschedule], "upper", TIERS) == reschedule


@pytest.mark.parametrize(("side", "winner_at"), [("upper", 600), ("lower", 720)])
def test_tighter_soft_bound_wins_at_an_equal_price(side, winner_at):
    bounds = [SoftBound(at=720, tier="main", per_min=10), SoftBound(at=600, tier="main", per_min=10)]

    assert merge_soft_bounds(bounds, side, TIERS).at == winner_at


def test_first_soft_bound_wins_a_full_tie():
    first = SoftBound(at=600, tier="main", per_min=10)

    assert merge_soft_bounds([first, first.model_copy()], "upper", TIERS) is first


def test_no_soft_bounds_merge_to_none():
    assert merge_soft_bounds([], "lower", TIERS) is None


def test_soft_bound_in_a_tier_outside_the_order_is_an_error():
    with pytest.raises(ValueError) as error:
        merge_soft_bounds([SoftBound(at=600, tier="rating", per_min=1)], "upper", TIERS)

    assert error.value.args[0].key == "kernel.tier.unknown"
    assert error.value.args[0].params == {"tiers": "rating"}


def test_valid_solution_is_read():
    raw = json.dumps({"instance_id": "demo-1", "routes": {"e0": ["o0", "o1"]}, "cost": 7, "stats": {"threads": 4}})

    assert read_solution(raw, make_instance()).routes == {"e0": ("o0", "o1")}


@pytest.mark.parametrize(
    ("instance_id", "routes", "key"),
    [
        ("demo-2", {"e0": ["o0"]}, "kernel.solution.instance"),
        ("demo-1", {"e9": ["o1"]}, "kernel.solution.route"),
        ("demo-1", {"e1": ["o9"]}, "kernel.solution.order"),
        ("demo-1", {"e0": ["o1"], "e1": ["o1"]}, "kernel.solution.duplicate"),
        ("demo-1", {"e1": ["o0"]}, "kernel.solution.allowed"),
    ],
)
def test_solution_that_does_not_fit_the_instance_is_rejected(instance_id, routes, key):
    raw = json.dumps({"instance_id": instance_id, "routes": routes})

    with pytest.raises(ValueError) as error:
        read_solution(raw, make_instance())

    assert error.value.args[0].key == key


def test_unknown_answer_fields_are_ignored():
    raw = json.dumps({"instance_id": "demo-1", "routes": {"e0": ["o0"]}, "engine": "vrp-rs 0.9"})

    assert read_solution(raw, make_instance()).routes == {"e0": ("o0",)}


@pytest.mark.parametrize(
    ("raw", "key"),
    [
        ('{"instance_id": "demo-1", "routes": {"e0": "o0"}}', "kernel.solution.schema"),
        ("not json", "kernel.solution.schema"),
        ('{"version": 2, "instance_id": "demo-1", "routes": {}}', "kernel.solution.version"),
    ],
)
def test_malformed_solution_json_is_rejected_with_a_reason(raw, key):
    with pytest.raises(ValueError) as error:
        read_solution(raw, make_instance())

    assert error.value.args[0].key == key


@pytest.mark.parametrize(
    "raw",
    [
        b" " * (MAX_SOLUTION_BYTES + 1),
        json.dumps({"instance_id": "я" * (MAX_SOLUTION_BYTES // 2), "routes": {}}, ensure_ascii=False),
    ],
)
def test_oversized_solution_is_rejected_before_parsing(raw):
    with pytest.raises(ValueError) as error:
        read_solution(raw, make_instance())

    assert error.value.args[0].key == "kernel.solution.size"


def two_crews() -> Instance:
    return make_instance().model_copy(update={"orders": (
        OrderSpec(id="o0", node=0, service_min=30),
        OrderSpec(id="o1", node=1, service_min=30, sync_gap_min=0),
    )})


def test_two_crew_order_stands_on_two_routes():
    raw = json.dumps({"instance_id": "demo-1", "routes": {"e0": ["o1"], "e1": ["o1", "o0"]}})

    assert read_solution(raw, two_crews()).routes == {"e0": ("o1",), "e1": ("o1", "o0")}


@pytest.mark.parametrize(
    ("routes", "key"),
    [({"e0": ["o1"]}, "kernel.solution.sync"), ({"e0": ["o1", "o1"]}, "kernel.solution.duplicate")],
)
def test_two_crew_order_on_one_route_is_rejected(routes, key):
    with pytest.raises(ValueError) as error:
        read_solution(json.dumps({"instance_id": "demo-1", "routes": routes}), two_crews())

    assert error.value.args[0].key == key


@pytest.mark.parametrize(
    "build",
    [
        lambda: OrderSpec(id="o0", node=0, service_min=30, drop={"main": -10**18}),
        lambda: PairSpec(route="e0", order="o0", price={"main": -1}),
        lambda: LegSpec(tier="main", matrix=((0, -5), (5, 0))),
        lambda: TravelMatrix(time_min=((0, 1), (1, 0)), distance_m=((0, -1), (1, 0))),
    ],
)
def test_negative_price_or_matrix_value_is_rejected(build):
    with pytest.raises(ValidationError):
        build()


@pytest.mark.parametrize("limits", [Limits(), Limits(total=2**70)])
def test_cost_sum_above_int64_is_over_the_limit_of_any_engine(limits):
    supports = Supports(features=frozenset(), limits=limits)

    reason = exceeded_limit("engine-external", make_instance(per_m={"main": 2**62}), supports)

    assert reason.key == "kernel.engine.limit"
    assert (reason.params["limit"], reason.params["max"]) == ("total", 2**63 - 1)


@pytest.mark.parametrize("seed", [-1, 2**31])
def test_seed_outside_the_engine_range_is_rejected(seed):
    with pytest.raises(ValidationError):
        Search(time_limit_s=5, no_improve_s=2, seed=seed)


@pytest.mark.parametrize(
    "build",
    [
        lambda: Window(start=-1, end=600),
        lambda: Window(start=600, end=1441),
        lambda: SoftBound(at=-300, tier="main", per_min=1),
        lambda: BreakRule(earliest=-1, latest=780, minutes=45),
        lambda: BreakRule(earliest=780, latest=1441, minutes=45),
        lambda: RouteSpec(id="e0", mode="car", start_node=0, initial_load_min=-60),
    ],
)
def test_time_outside_the_day_is_rejected(build):
    with pytest.raises(ValidationError):
        build()


@pytest.mark.parametrize("version", [1, 2])
def test_answer_up_to_the_instance_vocabulary_version_is_read(version):
    newer = make_instance().model_copy(update={"version": 2})
    raw = json.dumps({"version": version, "instance_id": "demo-1", "routes": {"e0": ["o0"]}})

    assert read_solution(raw, newer).routes == {"e0": ("o0",)}


@pytest.mark.parametrize(("sync_gap_min", "main", "emergency"), [(None, 17, 3), (0, 27, 5)])
def test_pair_bound_counts_only_the_required_crews_and_preserves_raw_prices(sync_gap_min, main, emergency):
    pairs = (
        PairSpec(route="e0", order="o0", price={"main": 1, "emergency": 1}),
        PairSpec(route="e0", order="o0", price={"main": 12, "emergency": 1}),
        PairSpec(route="e1", order="o0", price={"main": 10, "emergency": 2}),
        PairSpec(route="e2", order="o0", price={"main": 8, "emergency": 3}),
        PairSpec(route="e2", order="o1", price={"main": 4}),
    )
    instance = make_instance(routes=3, pairs=pairs)
    instance = instance.model_copy(update={"orders": (
        instance.orders[0].model_copy(update={"sync_gap_min": sync_gap_min}), instance.orders[1],
    )})
    supports = Supports(features=frozenset(), limits=Limits(price=12))

    assert cost_bound(instance, "main") == main
    assert cost_bound(instance, "emergency") == emergency
    assert tier_costs(instance)[1] == {"emergency": 1, "main": 1}
    assert exceeded_limit("engine-external", instance, supports) is None
