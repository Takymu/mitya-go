import pytest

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
ORDERS = (order("north", 5_000), order("south", -5_000))
ENGINEERS = (engineer("e1"), engineer("e2"))


def used(evaluation):
    return {engineer_id for engineer_id, route in evaluation.routes.items() if route.visits}


def test_a_set_number_of_engineers_holds_through_the_kernel(tmp_path, monkeypatch):
    plugins = (*TOY_PROVIDERS, *OBJECTIVE, TOY_ENGINE)
    runtime = make_runtime(tmp_path, monkeypatch, ORDERS, ENGINEERS, plugins)

    plan, evaluation = planned(runtime, {"fleet-size": {"engineers": 1}})

    assert plan.notes == () and evaluation.violations == () and evaluation.unassigned == ()
    assert used(evaluation) == {"e1"} and evaluation.cost["engineers"] == 0


@pytest.mark.slow
@pytest.mark.parametrize(
    ("settings", "end", "engineers", "unplaced"),
    [
        ({}, 720, 1, 0),
        ({"engineers": 2}, 720, 2, 0),
        ({"engineers": 1}, 600, 1, 1),
    ],
    ids=["one engineer covers the day", "two engineers save mileage", "one engineer leaves a job"],
)
def test_ortools_uses_as_few_engineers_as_coverage_allows_or_the_set_number(
    tmp_path, monkeypatch, settings, end, engineers, unplaced
):
    day_shift = shift(end)
    plugins = (*TOY_PROVIDERS, day_shift.MANIFEST.id, *OBJECTIVE, "engine-ortools")
    runtime = make_runtime(tmp_path, monkeypatch, ORDERS, ENGINEERS, plugins, extra_toys=(day_shift,))

    plan, evaluation = planned(runtime, {"fleet-size": settings})

    assert plan.engine.startswith("engine-ortools") and evaluation.violations == ()
    assert (len(used(evaluation)), len(evaluation.unassigned)) == (engineers, unplaced)
