import pytest

from planner.kernel.changes import Block
from planner.kernel.messages import message
from planner.kernel.records import ORDER_CANCELLED, ORDER_POSTPONED, Event
from planner.kernel.runtime import day
from planner.kernel.runtime.view import open_view

from tests.plugins.engine_baseline.demo import DAY, DISPATCHER, RULES, SCENARIO, compute, make_runtime, selected
from tests.plugins.engine_baseline.demo import stage_one

BASELINE = (*RULES, "engine-baseline")
LATE_EVENING = 18 * 60 + 30


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    return make_runtime(tmp_path, monkeypatch, (*RULES, "demo-coverage", "engine-ortools", "engine-baseline"))


def placed(routes):
    return {engineer_id: tuple(order_ids) for engineer_id, order_ids in routes.items() if order_ids}


def test_a_plan_layer_with_only_the_baseline_engine_gives_the_stage_one_baseline_on_the_demo(runtime):
    outcome = compute(runtime, BASELINE)

    assert outcome.plan.engine == "engine-baseline@1.0.0"
    assert placed(outcome.plan.routes) == stage_one()
    assert outcome.evaluation.violations == ()
    assert len(outcome.evaluation.unassigned) == len(SCENARIO.orders) - sum(map(len, stage_one().values()))


def test_the_persisted_baseline_is_first_feasible_and_is_created_only_once(runtime):
    plan = day.ensure_baseline(runtime, DAY.id)

    assert placed(plan.routes) == stage_one()
    assert (plan.name, plan.engine, plan.status, plan.origin) == ("Базовый", "engine-baseline@1.0.0", "draft", "baseline")
    assert runtime.store.cached(plan.id, plan.version).violations == ()
    assert day.ensure_baseline(runtime, DAY.id) == plan


def test_orders_and_engineers_are_taken_in_the_order_they_reached_the_day_as_in_stage_one(tmp_path, monkeypatch):
    arrived = SCENARIO.model_copy(update={"orders": SCENARIO.orders[::-1], "engineers": SCENARIO.engineers[::-1]})
    runtime = make_runtime(tmp_path, monkeypatch, BASELINE, arrived)

    outcome = compute(runtime, BASELINE)

    assert placed(outcome.plan.routes) == stage_one(arrived)
    assert outcome.evaluation.violations == ()


def test_cancelled_and_postponed_orders_are_skipped_as_in_stage_one(runtime):
    events = (
        Event("cancel", 0, ORDER_CANCELLED, {"order_id": "V-001"}),
        Event("postpone", 0, ORDER_POSTPONED, {"order_id": "V-002", "until": 1439}),
    )
    scenario = SCENARIO.model_copy(deep=True)
    scenario.orders_by_id["V-001"].attributes["cancelled_at"] = "00:00"
    scenario.orders_by_id["V-002"].attributes["postponed_until"] = "23:59"

    outcome = compute(runtime, BASELINE, events)

    assert placed(outcome.plan.routes) == stage_one(scenario)


def test_a_replan_keeps_the_visits_already_made_and_appends_new_ones_after_them(runtime):
    plan = selected(runtime, BASELINE)
    cancel = Event("cancel", LATE_EVENING, ORDER_CANCELLED, {"order_id": "V-066"})

    outcome = compute(runtime, BASELINE, (cancel,), base_id=plan.id)

    kept = {engineer_id: tuple(o for o in order_ids if o != "V-066") for engineer_id, order_ids in stage_one().items()}
    assert placed(outcome.plan.routes) == kept
    assert outcome.evaluation.violations == ()


def test_a_baseline_plan_explains_itself_to_the_dispatcher(runtime):
    plan = selected(runtime, BASELINE)
    view = open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, 0), plan.params, plan)

    lines = view.explain(view.evaluate(plan.routes))

    assert [line.message for line in lines] == [message("engine-baseline", "plan")]


def test_the_baseline_stops_at_the_budget_and_keeps_the_routes_built_so_far(runtime):
    outcome = compute(runtime, (*BASELINE, "demo-slow"), settings={"kernel": {"time_limit_s": 1}})

    full = stage_one()
    built = placed(outcome.plan.routes)
    assert 0 < sum(map(len, built.values())) < sum(map(len, full.values())) // 2
    assert all(full[engineer_id][: len(order_ids)] == order_ids for engineer_id, order_ids in built.items())
    assert outcome.evaluation.violations == ()


def test_a_violation_of_the_order_without_an_engineer_keeps_it_off_every_route(runtime):
    outcome = compute(runtime, (*BASELINE, "demo-check"))

    scenario = SCENARIO.model_copy(deep=True)
    scenario.orders_by_id["V-001"].attributes["cancelled_at"] = "00:00"
    assert placed(outcome.plan.routes) == stage_one(scenario)
    assert outcome.evaluation.violations == ()


def test_a_plugin_that_needs_more_than_the_baseline_honours_excludes_it(runtime):
    outcome = compute(runtime, (*BASELINE, "demo-tiers"))

    assert isinstance(outcome, Block) and outcome.reason.key == "kernel.engine.features"


@pytest.mark.slow
def test_with_the_ortools_engine_listed_first_the_baseline_is_not_used(runtime):
    outcome = compute(runtime, (*RULES, "demo-coverage", "engine-ortools", "engine-baseline"))

    assert outcome.plan.engine == "engine-ortools@1.0.0"
    assert placed(outcome.plan.routes) != stage_one()
