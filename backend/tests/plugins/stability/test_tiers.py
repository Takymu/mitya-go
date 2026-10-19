import pytest
from planner.kernel.vocabulary import cost_bound
from planner.plugins import load_balance, stability, zones

from tests.plugins.stability.kernel import (
    OURS,
    make_runtime,
    planned,
    ranked,
    unavailable,
    view_of,
)


def highest(settings):
    return {
        key: field["maximum"] for key, field in settings.model_json_schema()["properties"].items() if "maximum" in field
    }


HIGHEST = {
    "zones": highest(zones.Settings),
    "stability": highest(stability.Settings),
    "load-balance": highest(load_balance.Settings),
}


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    return make_runtime(tmp_path, monkeypatch, OURS)


def test_at_the_highest_prices_a_placed_order_still_beats_any_zone_change_and_load(runtime):
    _, base = planned(runtime, HIGHEST)
    view = view_of(runtime, HIGHEST, base)

    everything = view.evaluate({"e2": ("o3", "o1", "o4", "o2")})
    one_left_out = view.evaluate({"e1": ("o1", "o2", "o3")})

    assert everything.cost["km"] > one_left_out.cost["km"]
    assert ranked(everything) < ranked(one_left_out)


def test_the_engine_sees_one_dropped_order_dearer_than_every_price_of_these_plugins(runtime):
    _, base = planned(runtime)

    outcome, _ = planned(runtime, HIGHEST, base=base)

    below = cost_bound(view_of(runtime, HIGHEST, base).instance(), "km")
    assert below > 0
    assert all(spec.drop["km"] > below for spec in outcome.instance.orders)


@pytest.mark.slow
def test_the_ortools_engine_places_every_order_at_the_highest_prices(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, OURS, engine="engine-ortools")
    settings = {**HIGHEST, "kernel": {"time_limit_s": 5, "no_improve_s": 2}}
    _, base = planned(runtime, settings)

    outcome, _ = planned(runtime, settings, events=(unavailable("e1"),), base=base)

    assert outcome.evaluation.unassigned == ()
    assert set(outcome.plan.routes["e2"]) == {"o1", "o2", "o3", "o4"}
    assert outcome.evaluation.cost["km"] >= 4 * HIGHEST["stability"]["price_m"]
