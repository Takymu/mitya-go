import sys
from dataclasses import replace

import pytest
from pydantic import ValidationError

from planner.kernel.api import Nodes
from planner.kernel.changes import Delete, Put
from planner.kernel.evaluation import Evaluation
from planner.kernel.messages import message
from planner.kernel.records import Order, Route, Visit
from planner.kernel.terms import DistancePrice, DropPrice, PairPrice, SoftEnd
from planner.plugins.short_day import Settings, explanations, objective
from tests.kernel.fakes import FakeView
from tests.plugins.stability.kernel import CLOCK, DAY, DISPATCHER, OFFICE, make_runtime, module, planned, view_of

NODES = Nodes(points=(), order_node={}, start_node={"e1": 0, "e2": 1}, travel={})
SEARCH = {"time_limit_s": 1, "no_improve_s": 1}


def test_settings_defaults_boundaries_and_immutability():
    settings = Settings()
    assert (settings.enabled, settings.after_min, settings.per_min, settings.engineers) == (False, 1020, 1000, ())
    assert Settings(after_min=0, per_min=0).after_min == 0
    assert Settings(after_min=1440, engineers=["e1"]).engineers == ("e1",)
    with pytest.raises(ValidationError):
        settings.after_min = 100


@pytest.mark.parametrize("values", [{"after_min": -1}, {"after_min": 1441}, {"per_min": -1}, {"extra": 1}])
def test_invalid_settings_are_rejected(values):
    with pytest.raises(ValidationError):
        Settings.model_validate(values)


def test_objective_is_off_by_default_and_prices_only_selected_engineers_in_km():
    assert tuple(objective(FakeView(), NODES)) == ()
    all_engineers = FakeView(settings={"enabled": True})
    assert tuple(objective(all_engineers, NODES)) == (SoftEnd("e1", 1020, "km", 1000), SoftEnd("e2", 1020, "km", 1000))
    selected = FakeView(settings={"enabled": True, "after_min": 900, "per_min": 20, "engineers": ["e2", "unknown"]})
    assert tuple(objective(selected, NODES)) == (SoftEnd("e2", 900, "km", 20),)


def test_explanations_use_validator_end_times_and_selected_engineers():
    evaluation = Evaluation(routes={
        "e1": Route("e1", visits=(Visit("o1", 1020, 1020, 1020, 1032),), end=1032),
        "e2": Route("e2", visits=(Visit("o2", 1020, 1020, 1020, 1040),), end=1040),
        "e3": Route("e3", visits=(Visit("o3", 1000, 1000, 1000, 1020),), end=1020),
        "e4": Route("e4", end=1060),
    })
    assert tuple(explanations(evaluation, FakeView())) == ()
    view = FakeView(settings={"enabled": True, "engineers": ["e1", "e3", "e4"]})
    (line,) = explanations(evaluation, view)
    assert line.engineer_id == "e1" and line.order_id is None and line.topic == "short-day"
    assert line.message == message("short-day", "explain.late-end", end="17:12", limit="17:00", minutes=12)


@pytest.fixture
def runtime_factory(tmp_path, monkeypatch):
    def build(tier="coverage", rating=False):
        def terms(view, nodes):
            yield DistancePrice("km", 1)
            yield from (DropPrice(order_id, tier, 1) for order_id in nodes.order_node)
            if rating:
                yield from (PairPrice("e2", order_id, "rating", 1) for order_id in nodes.order_node)

        plugin = module("toy-short", lambda api: api.add("objective", terms), uses=("distance-price", "drop-price", "pair-price"))
        monkeypatch.setitem(sys.modules, plugin.__name__, plugin)
        runtime = make_runtime(
            tmp_path,
            monkeypatch,
            ("short-day", "fleet-size", "time-windows", "toy-short"),
            engine="engine-ortools",
        )
        near = Order("o1", replace(OFFICE, lon=OFFICE.lon + 2 / 63), fields={"window_start": 100, "window_end": 1440})
        far = Order("o2", replace(OFFICE, lon=OFFICE.lon + 32 / 63))
        runtime.store.apply(
            DAY.id,
            DISPATCHER,
            "kernel.import",
            [Put(near), Put(far), Delete(Order, "o3"), Delete(Order, "o4")],
            CLOCK,
        )
        return runtime

    return build


def compute(runtime, **settings):
    outcome, _ = planned(runtime, {"kernel": SEARCH, "short-day": {"enabled": True, **settings}})
    assert outcome.evaluation.violations == ()
    return outcome


def test_short_day_reorders_a_route_before_the_limit_without_losing_coverage(runtime_factory):
    runtime = runtime_factory()
    off = compute(runtime, enabled=False, after_min=200)
    on = compute(runtime, after_min=200, per_min=5000)
    off_routes = [route for route in off.evaluation.routes.values() if route.visits]
    on_routes = [route for route in on.evaluation.routes.values() if route.visits]

    assert off.evaluation.unassigned == on.evaluation.unassigned == ()
    assert len(off_routes) == len(on_routes) == 1
    assert tuple(visit.order_id for visit in off_routes[0].visits) == ("o1", "o2")
    assert tuple(visit.order_id for visit in on_routes[0].visits) == ("o2", "o1")
    assert on_routes[0].end == 184 < 200 < off_routes[0].end == 220
    assert on.evaluation.cost["coverage"] == off.evaluation.cost["coverage"] == 0
    assert on_routes[0].distance_m > off_routes[0].distance_m


@pytest.mark.parametrize("tier", ["emergency", "pinned", "coverage"])
def test_even_a_large_short_day_price_never_drops_higher_tier_orders(runtime_factory, tier):
    outcome = compute(runtime_factory(tier=tier), after_min=0, per_min=1_000_000)

    assert outcome.evaluation.unassigned == ()
    assert outcome.evaluation.cost[tier] == 0
    assert sum(len(route.visits) for route in outcome.evaluation.routes.values()) == 2


def test_rating_stays_above_short_day_even_if_another_engineer_would_finish_for_free(runtime_factory):
    runtime = runtime_factory(rating=True)
    outcome = compute(runtime, after_min=0, per_min=1_000_000, engineers=["e1"])
    view = view_of(runtime, {"short-day": {"enabled": True, "after_min": 0, "per_min": 1_000_000, "engineers": ["e1"]}})
    alternative = view.evaluate({"e2": ("o2", "o1")})

    assert outcome.plan.routes["e1"] == ("o2", "o1")
    assert outcome.evaluation.cost["rating"] == 0 < alternative.cost["rating"]
    assert outcome.evaluation.cost["km"] > alternative.cost["km"]


def test_fewer_engineers_stays_above_short_day_even_if_splitting_finishes_earlier(runtime_factory):
    runtime = runtime_factory()
    outcome = compute(runtime, after_min=100, per_min=1_000_000)
    view = view_of(runtime, {"short-day": {"enabled": True, "after_min": 100, "per_min": 1_000_000}})
    alternative = view.evaluate({"e1": ("o1",), "e2": ("o2",)})

    assert outcome.evaluation.unassigned == alternative.unassigned == ()
    assert outcome.evaluation.cost["engineers"] == 1 < alternative.cost["engineers"] == 2
    assert outcome.evaluation.cost["km"] > alternative.cost["km"]


def test_an_unsupported_engine_reports_the_dropped_soft_end_only_when_enabled(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, ("short-day",))
    on = compute(runtime)
    off = compute(runtime, enabled=False)

    assert all(route.soft_end is None for route in on.instance.routes)
    assert message("kernel", "engine.dropped", plugin="short-day", feature="soft-route-end", engine="toy-engine") in on.plan.notes
    assert [note for note in off.plan.notes if note.key == "kernel.engine.dropped"] == []
    assert on.plan.engine.startswith("toy-engine@") and off.plan.engine.startswith("toy-engine@")
