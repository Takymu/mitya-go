import json
from pathlib import Path

import pytest
from planner.kernel import KERNEL
from planner.kernel.changes import Block
from planner.kernel.messages import message
from planner.kernel.records import Engineer
from planner.kernel.runtime import day
from planner.kernel.runtime.read import answer
from planner.kernel.settings import Layer
from planner.kernel.terms import Allowed
from planner.plugins.data_beeline.beeline import classify, load_rules
from planner.plugins.data_beeline.scenario import ScenarioIn, order_record

from tests.kernel.runtime.test_end_to_end import module
from tests.plugins.coverage_tiers.kernel import (
    DAY,
    DISPATCHER,
    READY_AT,
    TOY_ENGINE,
    TOY_PROVIDERS,
    engineer,
    make_runtime,
    order,
    params,
    view_of,
)

PLUGINS = (*TOY_PROVIDERS, "coverage-tiers", TOY_ENGINE)
ORDERS = (
    order("burst", 2_000, priority="urgent", priority_tier=1, window_start=600, reported_at=580),
    order("connect", 3_000, priority="normal", priority_tier=2),
    order("repair", 4_000, priority="normal", priority_tier=3),
    order("live", 5_000, priority="urgent", priority_tier=1, window_start=480, reported_live=True, reported_at=400),
)


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    return make_runtime(tmp_path, monkeypatch, ORDERS, (engineer("e1"),), PLUGINS)


def drops(view):
    return {spec.id: spec.drop for spec in view.instance().orders}


def test_an_emergency_is_priced_only_in_the_emergency_tier(runtime):
    assert drops(view_of(runtime))["burst"] == {"emergency": 1}


def test_a_connection_outweighs_two_repairs_but_not_three(runtime):
    price = drops(view_of(runtime))

    assert 2 * price["repair"]["coverage"] < price["connect"]["coverage"] < 3 * price["repair"]["coverage"]


def test_the_dispatcher_weight_sets_how_many_repairs_a_connection_is_worth(runtime):
    price = drops(view_of(runtime, {"coverage-tiers": {"connection_weight": 4}}))

    assert price["connect"]["coverage"] == 4 * price["repair"]["coverage"]


REFUSED = Block(message(KERNEL, "plugin.settings", plugin="coverage-tiers"))


@pytest.mark.parametrize("weight", [2.04, 2.95, 0.25])
def test_a_weight_between_tenths_of_a_repair_is_refused_as_a_setting(runtime, weight):
    assert params(runtime, {"coverage-tiers": {"connection_weight": weight}}) == REFUSED


@pytest.mark.parametrize("price", ["late_per_min", "live_late_per_min"])
def test_a_minute_of_emergency_waiting_dearer_than_a_live_one_is_refused_as_a_setting(runtime, price):
    assert params(runtime, {"coverage-tiers": {price: 1001}}) == REFUSED


def test_every_metre_of_a_route_costs_one_in_the_km_tier(runtime):
    assert view_of(runtime).instance().per_m == {"km": 1}


def test_an_emergency_waits_at_a_price_per_minute_after_its_window_opens_or_now(runtime):
    upper = {spec.id: spec.soft_upper for spec in view_of(runtime, at_s=33_000).instance().orders}

    assert (upper["burst"].at, upper["burst"].tier, upper["burst"].per_min) == (600, "km", 50)
    assert (upper["live"].at, upper["live"].per_min) == (550, 1000)
    assert upper["repair"] is None


@pytest.mark.parametrize(
    ("shifts", "waits_from"),
    [({"e1": 660, "e2": 600}, 600), ({}, READY_AT)],
    ids=["first shift start", "start point readiness"],
)
def test_an_emergency_without_a_window_waits_from_the_first_engineer_ready(tmp_path, monkeypatch, shifts, waits_from):
    engineers = tuple(Engineer(id, id, "car", fields={"shift_start": shifts.get(id)}) for id in ("e1", "e2"))
    runtime = make_runtime(tmp_path, monkeypatch, (order("burst", 2_000, priority="urgent"),), engineers, PLUGINS)

    assert view_of(runtime).instance().orders[0].soft_upper.at == waits_from


COVERAGE = ("emergency", "connection", "repair", "addon")


def values(evaluation):
    return {metric.key: metric.value for metric in evaluation.metrics if metric.key.startswith("coverage-tiers.")}


def test_metrics_count_placed_orders_by_tier_and_the_emergency_response_from_validator_times(runtime):
    evaluation = view_of(runtime).evaluate({"e1": ("live", "burst", "connect")})

    assert values(evaluation) == {
        "coverage-tiers.emergency": 2,
        "coverage-tiers.connection": 1,
        "coverage-tiers.repair": 0,
        "coverage-tiers.addon": 0,
        "coverage-tiers.response-median": 150,
        "coverage-tiers.response-max": 150,
        "coverage-tiers.response-over-norm": 1,
    }


def test_no_response_is_reported_while_no_emergency_with_a_report_time_is_placed(runtime):
    evaluation = view_of(runtime).evaluate({"e1": ("connect",)})

    assert set(values(evaluation)) == {f"coverage-tiers.{name}" for name in COVERAGE}


def test_an_unplaced_emergency_is_explained_as_not_placed_in_this_run(runtime):
    view = view_of(runtime)
    lines = view.explain(view.evaluate({"e1": ("connect",)}))

    unplaced = {line.order_id for line in lines if line.message.key == "coverage-tiers.explain.emergency-not-placed"}
    assert unplaced == {"burst", "live"}


def test_the_plan_card_names_the_connection_weight(runtime):
    view = view_of(runtime, {"coverage-tiers": {"connection_weight": 3}})
    lines = view.explain(view.evaluate({"e1": ("connect",)}))

    weight = [line.message.params for line in lines if line.message.key == "coverage-tiers.explain.connection-weight"]
    assert weight == [{"weight": 3.0}]


DEMO = ScenarioIn.model_validate(json.loads((Path(__file__).parents[4] / "data/scenarios/demo.json").read_text()))
DEMO_ORDERS = tuple(map(order_record, DEMO.orders))
ADDONS = frozenset(item.id for item in DEMO_ORDERS if item.fields["work_type"] == "Дозаказ")
NO_ADDONS = module(
    "toy-no-addons",
    lambda api: api.add("constraints", lambda view, nodes: [Allowed(id, frozenset()) for id in ADDONS]),
    uses=("allowed",),
)


def committed(runtime, plugins):
    layer = Layer(name="plan", plugins=plugins)
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=day.params_for(runtime, (layer,)))
    return day.commit(runtime, request, day.compute(runtime, request))


def test_add_on_orders_have_their_own_coverage_metric(tmp_path, monkeypatch):
    staff = tuple(engineer(f"e{index}") for index in range(1, 5))
    runtime = make_runtime(tmp_path, monkeypatch, DEMO_ORDERS, staff, PLUGINS, extra_toys=(NO_ADDONS,))
    a, b = committed(runtime, PLUGINS), committed(runtime, (*PLUGINS, NO_ADDONS.MANIFEST.id))

    evaluation = view_of(runtime, plan=a).evaluate(a.routes)
    metrics = {metric.key: metric.value for metric in evaluation.metrics}
    compared = {row.key: row for row in answer(runtime, DISPATCHER, "kernel.compare", {"a": a.id, "b": b.id}).metrics}

    assert len(ADDONS) == 6 and evaluation.unassigned == ()
    assert metrics["coverage-tiers.addon"] == 6 and metrics["coverage-tiers.repair"] == 26
    assert sum(metrics[f"coverage-tiers.{name}"] for name in COVERAGE) == metrics["kernel.placed"] == len(DEMO_ORDERS)
    assert (compared["coverage-tiers.addon"].a, compared["coverage-tiers.addon"].b) == (6, 0)
    assert compared["coverage-tiers.addon"].verdict == "worse"
    assert compared["coverage-tiers.repair"].verdict == "same"


def test_an_add_on_is_recognised_whatever_the_case_of_its_work_type(tmp_path, monkeypatch):
    orders = (order("a1", 1_000, priority_tier=3, work_type="ДОЗАКАЗ"), order("a2", 2_000, work_type="дозаказ"))
    runtime = make_runtime(tmp_path, monkeypatch, orders, (engineer("e1"),), PLUGINS)

    evaluation = view_of(runtime).evaluate({"e1": ("a1", "a2")})

    assert values(evaluation)["coverage-tiers.addon"] == 2 and values(evaluation)["coverage-tiers.repair"] == 0


def test_an_add_on_known_only_by_its_hd_type_is_counted_as_an_add_on(tmp_path, monkeypatch):
    rules = load_rules(Path(__file__).parents[4] / "data/config/normatives.csv")
    norm = classify(rules, "", "Дозаказ роутера")
    fields = {"work_type": "", "hd_type": "Дозаказ роутера", "priority_tier": norm.priority_tier, "normative": norm.name}
    runtime = make_runtime(tmp_path, monkeypatch, (order("a1", 1_000, **fields),), (engineer("e1"),), PLUGINS)

    evaluation = view_of(runtime).evaluate({"e1": ("a1",)})

    assert values(evaluation)["coverage-tiers.addon"] == 1 and values(evaluation)["coverage-tiers.repair"] == 0
