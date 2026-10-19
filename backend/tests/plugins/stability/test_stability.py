from types import MappingProxyType

import pytest
from planner.kernel.api import Nodes
from planner.kernel.records import Event, Order, Plan, Point
from planner.kernel.settings import KernelSettings, VariantParams
from planner.kernel.terms import PairPrice
from planner.plugins.stability import objective

from tests.kernel.fakes import FakeView
from tests.plugins.stability.kernel import make_runtime, planned, unavailable

NODES = Nodes(
    points=(),
    order_node=MappingProxyType({"o1": 2, "o2": 3, "o5": 4}),
    start_node=MappingProxyType({"e1": 0, "e2": 1}),
    travel=MappingProxyType({}),
)
BASE = Plan(id="p1", day_id="d1", version=1, routes={"e1": ("o0", "o1"), "e2": ("o2",)}, params=VariantParams())


def added(order_id, priority):
    return (
        Event(id=f"new-{order_id}", at=600, kind="order-added", data={"order_id": order_id}),
        Order(id=order_id, point=Point(55.7, 37.7), fields={"priority": priority}),
    )


def priced(**view):
    return set(objective(FakeView(**view), NODES))


def test_a_plan_from_scratch_has_no_price_of_change():
    assert priced() == set()
    assert priced(plan=BASE, kernel=KernelSettings(from_scratch=True)) == set()


def test_handing_a_planned_order_to_another_engineer_costs_the_change_price():
    assert priced(plan=BASE) == {PairPrice("e2", "o1", "km", 3000), PairPrice("e1", "o2", "km", 3000)}


def test_an_order_of_an_engineer_who_left_costs_the_same_with_everyone():
    gone = Plan(id="p1", day_id="d1", version=1, routes={"e9": ("o1",)}, params=VariantParams())

    assert priced(plan=gone) == {PairPrice("e1", "o1", "km", 3000), PairPrice("e2", "o1", "km", 3000)}


def test_a_new_ordinary_order_fits_into_free_time_at_the_quiet_price():
    event, order = added("o5", "normal")

    assert {price.amount for price in priced(plan=BASE, events=(event,), records=(order,))} == {30_000}


@pytest.mark.parametrize("settings", [{}, {"price_m": 5000, "quiet_price_m": 9000}])
def test_an_emergency_may_rebuild_the_rest_of_the_day_at_the_usual_price(settings):
    quiet, ordinary = added("o5", "normal")
    alarm, urgent = added("o6", "urgent")
    events = (quiet, alarm)

    amounts = {
        price.amount for price in priced(plan=BASE, events=events, records=(ordinary, urgent), settings=settings)
    }

    assert amounts == {settings.get("price_m", 3000)}


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    return make_runtime(tmp_path, monkeypatch, ("stability",))


def test_a_replan_through_the_kernel_prices_each_handed_over_order(runtime):
    _, base = planned(runtime)

    outcome, _ = planned(runtime, events=(unavailable("e1"),), base=base)

    assert base.routes["e1"] == ("o1", "o2", "o3", "o4")
    assert {(pair.route, pair.order): pair.price for pair in outcome.instance.pairs} == {
        ("e2", order_id): {"km": 3000} for order_id in ("o1", "o2", "o3", "o4")
    }
    assert outcome.evaluation.cost["km"] == 4 * 3000


def test_a_replan_reports_how_many_orders_went_to_another_engineer(runtime):
    first, base = planned(runtime)

    outcome, _ = planned(runtime, events=(unavailable("e1"),), base=base)

    assert moved(first.evaluation) == []
    assert moved(outcome.evaluation) == [4]


def moved(evaluation):
    return [metric.value for metric in evaluation.metrics if metric.key == "stability.moved"]
