import pytest
from planner.kernel import KERNEL
from planner.kernel.changes import Block, Put
from planner.kernel.messages import message
from planner.kernel.records import Plan, StatusFact
from planner.kernel.settings import VariantParams
from planner.kernel.terms import Allowed, RouteWindow

from tests.kernel.runtime.test_end_to_end import module
from tests.plugins.coverage_tiers.kernel import (
    CLOCK,
    DAY,
    DISPATCHER,
    TOY_ENGINE,
    TOY_PROVIDERS,
    engineer,
    make_runtime,
    order,
    params,
    planned,
    view_of,
)

PLUGINS = (*TOY_PROVIDERS, "fleet-size", TOY_ENGINE)
ORDERS = (order("o1", 1_000), order("o2", 2_000), order("o3", 30_000))
ENGINEERS = (engineer("far", 50_000), engineer("near", 0), engineer("mid", 25_000))


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    return make_runtime(tmp_path, monkeypatch, ORDERS, ENGINEERS, PLUGINS)


def fixed(view):
    return {spec.id: spec.fixed for spec in view.instance().routes}


def test_every_engineer_costs_one_in_the_engineers_tier(runtime):
    assert fixed(view_of(runtime)) == {"far": {"engineers": 1}, "near": {"engineers": 1}, "mid": {"engineers": 1}}


def work_o1(runtime, engineer_id):
    facts = (StatusFact(engineer_id, "o1", "started", 33_000), StatusFact(engineer_id, "o1", "finished", 34_800))
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.import", list(map(Put, facts)), CLOCK)


def test_an_engineer_who_has_already_worked_today_costs_nothing_more(runtime):
    work_o1(runtime, "near")

    assert fixed(view_of(runtime, at_s=36_000))["near"] == {}


def test_without_min_engineers_no_engineer_has_a_price(runtime):
    assert set(map(len, fixed(view_of(runtime, {"fleet-size": {"min_engineers": False}})).values())) == {0}


def test_a_variant_with_no_engineers_is_refused_as_a_setting(runtime):
    refused = Block(message(KERNEL, "plugin.settings", plugin="fleet-size"))

    assert params(runtime, {"fleet-size": {"engineers": 0}}) == refused


def allowed(view):
    return {spec.allowed for spec in view.instance().orders}


def test_a_set_number_of_engineers_keeps_those_nearest_to_the_orders_and_lifts_their_price(runtime):
    view = view_of(runtime, {"fleet-size": {"engineers": 2}})

    assert allowed(view) == {("mid", "near")}
    assert set(map(len, fixed(view).values())) == {0}


def test_the_busiest_engineers_of_the_base_plan_are_kept_first(runtime):
    base = Plan(id="x", day_id=DAY.id, version=1, routes={"far": ("o1", "o2", "o3")}, params=VariantParams())

    assert allowed(view_of(runtime, {"fleet-size": {"engineers": 1}}, plan=base)) == {("far",)}


def test_an_engineer_who_has_already_worked_today_stays_in_the_set_number(runtime):
    work_o1(runtime, "far")

    assert allowed(view_of(runtime, {"fleet-size": {"engineers": 2}}, at_s=36_000)) == {("far", "near")}


SKILLED = module(
    "toy-skill",
    lambda api: api.add("constraints", lambda view, nodes: [Allowed("burst", frozenset({"far"}))]),
    uses=("allowed",),
)


def test_a_set_number_keeps_the_engineers_who_can_take_the_orders_other_plugins_allow(tmp_path, monkeypatch):
    orders = (order("burst", 20_000, priority="urgent"), order("connect", 1_000, priority_tier=2))
    plugins = (*TOY_PROVIDERS, SKILLED.MANIFEST.id, "coverage-tiers", "fleet-size", TOY_ENGINE)
    runtime = make_runtime(
        tmp_path, monkeypatch, orders, (engineer("near", 0), engineer("far", 40_000)), plugins, extra_toys=(SKILLED,)
    )

    plan, evaluation = planned(runtime, {"fleet-size": {"engineers": 1}})

    assert evaluation.unassigned == () and plan.routes == {"far": ("burst", "connect"), "near": ()}


GONE = module(
    "toy-gone",
    lambda api: api.add("constraints", lambda view, nodes: [RouteWindow("gone", 0, 500)]),
    uses=("route-window",),
)


def test_a_set_number_skips_an_engineer_whose_shift_has_closed(tmp_path, monkeypatch):
    engineers = (engineer("gone", 0), engineer("far", 40_000))
    plugins = (*TOY_PROVIDERS, GONE.MANIFEST.id, "fleet-size", TOY_ENGINE)
    runtime = make_runtime(tmp_path, monkeypatch, ORDERS[:2], engineers, plugins, extra_toys=(GONE,))

    assert allowed(view_of(runtime, {"fleet-size": {"engineers": 1}})) == {("far",)}
