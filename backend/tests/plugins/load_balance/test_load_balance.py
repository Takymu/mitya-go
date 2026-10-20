from dataclasses import replace

import pytest
from planner.kernel.evaluation import Evaluation
from planner.kernel.records import EngineerState, Route, Visit
from planner.kernel.terms import LoadSpread
from planner.plugins.load_balance import metrics, objective

from tests.kernel.fakes import FakeView, empty_day
from tests.plugins.stability.kernel import make_runtime, planned


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    return make_runtime(tmp_path, monkeypatch, ("load-balance",))


def test_the_spread_minute_is_priced_in_the_km_tier():
    assert tuple(objective(FakeView(settings={"per_min": 120}), None)) == (LoadSpread("km", 120),)


def visit(order_id, travel_min, work_min, frozen=False):
    return Visit(order_id, 0, travel_min, travel_min, travel_min + work_min, travel_min=travel_min, frozen=frozen)


def test_mid_day_the_spread_is_the_busiest_final_load_minus_the_lightest_load_so_far():
    day = replace(
        empty_day("d1", 600),
        engineers={
            "e1": EngineerState("e1", free_at=600, load_min=200),
            "e2": EngineerState("e2", free_at=600, load_min=200),
            "e3": EngineerState("e3", free_at=600, load_min=0),
        },
    )
    routes = {
        "e1": Route("e1", visits=(visit("f1", 20, 180, frozen=True), visit("a", 10, 45), visit("b", 5, 25))),
        "e2": Route("e2", visits=(visit("f2", 30, 170, frozen=True), visit("c", 15, 45))),
        "e3": Route("e3", visits=(visit("f3", 0, 0, frozen=True),)),
    }

    (spread,) = metrics(Evaluation(routes=routes), FakeView(day=day))

    assert (spread.key, spread.value, spread.better, spread.unit) == ("load-balance.spread", 85, "lower", "min")


def test_a_day_through_the_kernel_reports_the_spread_it_prices(runtime):
    outcome, _ = planned(runtime)

    assert outcome.instance.load_spread == {"km": 300}
    assert outcome.evaluation.cost["km"] == 184 * 300
    assert [metric.value for metric in outcome.evaluation.metrics if metric.key == "load-balance.spread"] == [184]
