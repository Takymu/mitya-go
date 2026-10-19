import pytest
from planner.kernel.runtime import loader

from tests.plugins.coverage_tiers.kernel import (
    TOY_ENGINE,
    TOY_PROVIDERS,
    engineer,
    make_runtime,
    order,
    planned,
    shift,
)

OBJECTIVE = ("coverage-tiers", "fleet-size")
SHIFT = shift(645)
FAR_M = 30_000
NEAR_M = -5_000


def far(order_id, **fields):
    return order(order_id, FAR_M, **fields)


def repairs(count):
    return tuple(order(f"r{index}", NEAR_M, priority="normal", priority_tier=3) for index in range(count))


def placed(plan):
    return {order_id for route in plan.routes.values() for order_id in route}


def metric(evaluation, key):
    return next(item.value for item in evaluation.metrics if item.key == key)


def test_a_small_day_through_the_kernel_is_priced_in_the_six_deployer_tiers(tmp_path, monkeypatch):
    orders = (far("burst", priority="urgent", priority_tier=1, window_start=600), far("connect", priority_tier=2))
    plugins = (*TOY_PROVIDERS, *OBJECTIVE, TOY_ENGINE)
    runtime = make_runtime(tmp_path, monkeypatch, orders, (engineer("e1"), engineer("e2")), plugins)

    plan, evaluation = planned(runtime)

    assert plan.tiers == tuple(loader.deployer_layer().settings["kernel"]["tiers"]) == (
        "emergency", "pinned", "coverage", "rating", "engineers", "km"
    )
    assert plan.notes == () and evaluation.violations == ()
    assert dict(evaluation.cost) == {
        "emergency": 0,
        "pinned": 0,
        "coverage": 0,
        "rating": 0,
        "engineers": 2,
        "km": metric(evaluation, "kernel.distance"),
    }
    assert metric(evaluation, "coverage-tiers.emergency") == 1


@pytest.mark.slow
@pytest.mark.parametrize(
    ("orders", "expected"),
    [
        ((far("burst", priority="urgent", priority_tier=1), *repairs(3)), {"burst"}),
        ((far("connect", priority_tier=2), *repairs(2)), {"connect"}),
        ((far("connect", priority_tier=2), *repairs(3)), {"r0", "r1", "r2"}),
    ],
    ids=["an emergency over three repairs", "a connection over two repairs", "three repairs over a connection"],
)
def test_ortools_follows_the_tiers_when_the_shift_fits_only_one_side(tmp_path, monkeypatch, orders, expected):
    plugins = (*TOY_PROVIDERS, SHIFT.MANIFEST.id, *OBJECTIVE, "engine-ortools")
    runtime = make_runtime(tmp_path, monkeypatch, orders, (engineer("e1"),), plugins, extra_toys=(SHIFT,))

    plan, evaluation = planned(runtime)

    assert plan.engine.startswith("engine-ortools") and evaluation.violations == ()
    assert placed(plan) == expected
