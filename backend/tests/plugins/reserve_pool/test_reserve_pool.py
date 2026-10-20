import sys
import time
from dataclasses import replace
from types import SimpleNamespace

import pytest
from planner.kernel import FROZEN, KERNEL
from planner.kernel.api import Outcome, Query, query_spec
from planner.kernel.changes import Block
from planner.kernel.messages import message
from planner.kernel.records import Engineer, Order, Point
from planner.kernel.runtime import day
from planner.kernel.vocabulary import Limits
from planner.plugins import reserve_pool
from planner.plugins.reserve_pool import rounds
from planner.plugins.reserve_pool.pool import Clone, _below_excellent, _clones, profiles_of
from pydantic import BaseModel

from tests.plugins.emergency_reserve.kernel import (
    DAY,
    DISPATCHER,
    compute,
    make_runtime,
    module,
    params,
    view_of,
)

BASE = {"lat": 55.75, "lon": 37.60}
STAFF = (
    Engineer(id="e1", name="Иванов", mode="car", fields={"skills": ["local"], "start": BASE}),
    Engineer(id="e2", name="Петров", mode="car", fields={"skills": ["local"], "start": BASE}),
)


def orders(count, skill="local", prefix="o"):
    return tuple(
        Order(id=f"{prefix}{i:02}", point=Point(55.75 + i / 500, 37.60), fields={"skill": skill})
        for i in range(1, count + 1)
    )


def runtime_with(tmp_path, monkeypatch, day_orders, staff=STAFF):
    return make_runtime(tmp_path, monkeypatch, ("reserve-pool",), staff, day_orders)


def pool(**settings):
    return {"reserve-pool": settings}


def busy(outcome):
    return {engineer: len(route.visits) for engineer, route in outcome.evaluation.routes.items() if route.visits}


def clones_in(outcome):
    return sorted(change.record.id for change in outcome.changes if isinstance(change.record, Engineer))


def test_a_day_the_staff_covers_keeps_no_synthetic_engineers(tmp_path, monkeypatch):
    outcome = compute(runtime_with(tmp_path, monkeypatch, orders(5)))

    assert busy(outcome) == {"e1": 3, "e2": 2}
    assert clones_in(outcome) == []
    assert set(outcome.plan.routes) == {"e1", "e2"}


def test_the_pool_grows_in_rounds_until_every_order_is_placed_and_keeps_only_busy_clones(tmp_path, monkeypatch):
    outcome = compute(runtime_with(tmp_path, monkeypatch, orders(20)))

    assert outcome.evaluation.unassigned == () and outcome.evaluation.violations == ()
    assert len(clones_in(outcome)) == 5 and all(busy(outcome)[clone] for clone in clones_in(outcome))
    assert set(outcome.plan.routes) == {"e1", "e2", *clones_in(outcome)}
    assert [change.record.rounds for change in outcome.changes if hasattr(change.record, "rounds")] == [2]


def test_a_clone_copies_the_data_of_its_prototype(tmp_path, monkeypatch):
    outcome = compute(runtime_with(tmp_path, monkeypatch, orders(8)))

    clone = next(change.record for change in outcome.changes if isinstance(change.record, Engineer))
    assert (clone.mode, clone.fields) == ("car", {**STAFF[0].fields, "rating_tier": "good"})


def test_each_profile_grows_for_the_orders_only_it_can_take(tmp_path, monkeypatch):
    rescuer = Engineer(id="e3", name="Сидоров", mode="car", fields={"skills": ["emergency"], "start": BASE})
    runtime = runtime_with(tmp_path, monkeypatch, (*orders(4), *orders(5, "emergency", "s")), (*STAFF, rescuer))

    outcome = compute(runtime)

    assert outcome.evaluation.unassigned == ()
    assert [clone[:5] for clone in clones_in(outcome)] == ["R-e3-"]


def committed(runtime, settings=None):
    """План записан, как после расчёта в интерфейсе: его оценка и строки объяснений по виду этого плана."""
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params(runtime, settings))
    plan = day.commit(runtime, request, day.compute(runtime, request))
    view = view_of(runtime, settings, plan=plan)
    evaluation = view.evaluate(plan.routes)
    lines = {(line.engineer_id, line.message.key): line.message.params for line in view.explain(evaluation)}
    return evaluation, lines


def test_the_limit_stops_the_pool_and_the_rest_is_not_placed_in_this_run(tmp_path, monkeypatch):
    runtime = runtime_with(tmp_path, monkeypatch, orders(20))

    evaluation, lines = committed(runtime, pool(maximum_engineers=4))

    assert sorted(engineer for engineer in evaluation.routes if engineer.startswith("R-")) == ["R-e1-G002", "R-e1-X001"]
    assert len(evaluation.unassigned) == 8
    assert lines[None, "reserve-pool.limit"] == {"limit": 4}


def test_a_limit_the_staff_needs_no_room_beyond_is_not_reported(tmp_path, monkeypatch):
    runtime = runtime_with(tmp_path, monkeypatch, orders(5))

    evaluation, lines = committed(runtime, pool(maximum_engineers=2))

    assert evaluation.unassigned == ()
    assert (None, "reserve-pool.limit") not in lines


def test_a_variant_cannot_raise_the_limit_beyond_the_technical_one(tmp_path, monkeypatch):
    runtime = runtime_with(tmp_path, monkeypatch, orders(5))

    assert isinstance(params(runtime, pool(maximum_engineers=1_000_000)), Block)


def test_a_variant_cannot_move_the_hiring_price_into_another_tier(tmp_path, monkeypatch):
    runtime = runtime_with(tmp_path, monkeypatch, orders(5))

    assert view_of(runtime, pool(tier="emergency")).scoped("reserve-pool").settings["tier"] == "engineers"


def test_a_written_plan_keeps_its_synthetic_engineers_explained_and_counted(tmp_path, monkeypatch):
    evaluation, lines = committed(runtime_with(tmp_path, monkeypatch, orders(8)))
    metrics = {metric.key: metric.value for metric in evaluation.metrics}

    assert evaluation.violations == () and evaluation.unassigned == ()
    assert lines[None, "reserve-pool.used"] == {"count": 1}
    assert lines["R-e1-G002", "reserve-pool.clone"] == {"prototype": "Иванов"}
    assert metrics["reserve-pool.engineers"] == 1


def recorded(view, answers=None, offered=None):
    real = day.make_attempt(view, time.monotonic() + 60)
    given = []

    def attempt(changes=(), initial=None, time_limit_s=None):
        given.append(time_limit_s)
        if offered is not None:
            offered.append([change.record.id for change in changes if isinstance(change.record, Engineer)])
        planned = answers.pop(0) if answers else None
        return planned or real(changes, initial, time_limit_s)

    return attempt, given


def test_the_first_round_gets_half_of_the_budget_and_the_last_round_the_rest(tmp_path, monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(reserve_pool.pool, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    view = view_of(runtime_with(tmp_path, monkeypatch, orders(20)), pool(max_rounds=2))
    attempt, given = recorded(view)

    def two_seconds(*args, **kwargs):
        clock[0] += 2
        return attempt(*args, **kwargs)

    rounds(two_seconds, view.scoped("reserve-pool"))

    assert given == [3, 4]


def test_a_cancelled_round_cancels_the_calculation(tmp_path, monkeypatch):
    view = view_of(runtime_with(tmp_path, monkeypatch, orders(20)))
    cancelled = Block(message(KERNEL, "cancelled"))
    attempt, _ = recorded(view, [None, cancelled])

    assert rounds(attempt, view.scoped("reserve-pool")) == cancelled


def test_a_failed_later_round_keeps_the_plan_of_the_round_before(tmp_path, monkeypatch):
    view = view_of(runtime_with(tmp_path, monkeypatch, orders(20)))
    attempt, _ = recorded(view, [None, Block(message(KERNEL, "engine.none"))])

    answer = rounds(attempt, view.scoped("reserve-pool"))

    assert isinstance(answer, Outcome) and len(answer.evaluation.unassigned) == 14
    assert clones_in(answer) == []


@pytest.mark.slow
def test_with_ortools_short_shifts_get_synthetic_engineers_until_every_order_is_placed(tmp_path, monkeypatch):
    shift = {"shift_start": 600, "shift_end": 760}
    staff = tuple(replace(engineer, fields={**engineer.fields, **shift}) for engineer in STAFF)
    runtime = make_runtime(tmp_path, monkeypatch, ("reserve-pool", "toy-shift"), staff, orders(10), "engine-ortools")

    outcome = compute(runtime)

    assert outcome.evaluation.unassigned == () and outcome.evaluation.violations == ()
    assert clones_in(outcome) and all(busy(outcome)[clone] for clone in clones_in(outcome))


def test_a_block_is_one_excellent_two_good_and_one_lower_clone_named_as_in_the_first_stage(tmp_path, monkeypatch):
    view = view_of(runtime_with(tmp_path, monkeypatch, orders(8)))
    offered = []
    attempt, _ = recorded(view, offered=offered)

    rounds(attempt, view.scoped("reserve-pool"))

    assert offered == [[], ["R-e1-X001", "R-e1-G002", "R-e1-G003", "R-e1-L004"]]


def selected(runtime, settings=None):
    """План посчитан, записан и выбран: его занятые синтетические инженеры стали инженерами дня."""
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params(runtime, settings))
    plan = day.commit(runtime, request, day.compute(runtime, request))
    day.select(runtime, DISPATCHER, plan.id)
    return plan


def test_a_new_calculation_numbers_clones_after_the_ones_the_day_keeps(tmp_path, monkeypatch):
    runtime = runtime_with(tmp_path, monkeypatch, orders(8))
    assert [route for route in selected(runtime).routes if route.startswith("R-")] == ["R-e1-G002"]
    view = view_of(runtime).scoped("reserve-pool")

    made, limited = _clones(profiles_of(view), {"e1": 1}, tuple(view.all(Clone)), 1, 4)

    assert limited is False
    assert [clone.id for clone, _ in made] == [
        "R-e1-G003",
        "R-e1-L004",
        "R-e1-X005",
        "R-e1-G006",
    ]


def test_engineers_busy_until_different_minutes_still_share_one_profile(tmp_path, monkeypatch):
    idle = Engineer(id="e3", name="Сидоров", mode="car", fields=STAFF[0].fields)
    runtime = runtime_with(tmp_path, monkeypatch, orders(5), (*STAFF, idle))
    selected(runtime)
    view = view_of(runtime)
    assert [view.day.engineers[engineer].free_at for engineer in ("e1", "e2", "e3")] == [61, 62, 0]
    profiles = profiles_of(view.scoped("reserve-pool"))

    assert len(profiles) == 1
    assert profiles[0].members == ("e1", "e2", "e3")


def tiers(args, view):
    return {engineer.id: "lower" for engineer in view.all(Engineer)}


class NoArgs(BaseModel):
    model_config = FROZEN


class RatingSettings(BaseModel):
    model_config = FROZEN

    priority: bool = False


RATING = module(
    "toy-rating",
    lambda api: (
        api.add("queries", Query(tiers, NoArgs, dict[str, str]), key="tiers"),
        api.add("queries", Query(lambda args, view: view.settings.get("priority", False), NoArgs, bool), key="priority"),
    ),
    provides=("rating",),
    queries={"tiers": query_spec(NoArgs, dict[str, str]), "priority": query_spec(NoArgs, bool)},
    settings=RatingSettings.model_json_schema(),
)
RATING.Settings = RatingSettings


def test_with_ratings_a_busy_excellent_clone_grows_the_pool_by_the_busy_engineers_below_excellent(
    tmp_path, monkeypatch
):
    view = view_of(runtime_with(tmp_path, monkeypatch, orders(20))).scoped("reserve-pool")
    profile = profiles_of(view)[0]
    own = tuple(
        Clone(f"R-e1-{tier}{index:03}", "e1", tier, 1)
        for index, tier in enumerate(("X", "G", "G", "L"), 1)
    )
    routes = {engineer: ("o01",) for engineer in (*profile.members, *(clone.id for clone in own))}
    rated = {"e1": "lower", "e2": "good"}

    assert _below_excellent(profile, own, routes, rated) == 5
    assert _below_excellent(profile, own, {**routes, own[0].id: ()}, rated) == 0


def test_a_synthetic_engineer_costs_more_than_the_whole_staff(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, ("reserve-pool", "fleet-size"), STAFF, orders(8))
    outcome = compute(runtime)

    fixed = {spec.id: sum(spec.fixed.values()) for spec in outcome.instance.routes}
    assert fixed["e1"] == fixed["e2"] == 1
    assert all(fixed[route] > fixed["e1"] + fixed["e2"] for route in fixed if route.startswith("R-"))


@pytest.mark.slow
def test_with_ortools_a_staff_that_covers_the_day_keeps_every_clone_out(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, ("reserve-pool",), STAFF, orders(4), "engine-ortools")

    outcome = compute(runtime)

    assert outcome.evaluation.unassigned == () and clones_in(outcome) == []


@pytest.mark.parametrize("priority", [False, True])
def test_full_staff_coverage_grows_for_ratings_only_when_priority_is_active(tmp_path, monkeypatch, priority):
    monkeypatch.setitem(sys.modules, RATING.__name__, RATING)
    runtime = make_runtime(tmp_path, monkeypatch, ("reserve-pool", "toy-rating"), STAFF, orders(5))
    view = view_of(runtime, {"toy-rating": {"priority": priority}})
    offered = []
    attempt, _ = recorded(view, offered=offered)

    outcome = rounds(attempt, view.scoped("reserve-pool"))

    assert [len(ids) for ids in offered] == ([0, 8] if priority else [0])
    assert busy(outcome) == {"e1": 3, "e2": 2}
    assert clones_in(outcome) == []


def test_the_pool_respects_the_engine_route_limit_before_adding_clones(tmp_path, monkeypatch):
    runtime = runtime_with(tmp_path, monkeypatch, orders(20))
    engine = sys.modules["planner.plugins.toy_engine"]
    supports = engine.MANIFEST.supports.model_copy(update={"limits": Limits(routes=4)})
    monkeypatch.setattr(engine, "MANIFEST", engine.MANIFEST.model_copy(update={"supports": supports}))
    runtime.registry.cache_clear()

    outcome = compute(runtime)

    assert len(outcome.instance.routes) == 4
    assert len(clones_in(outcome)) == 2
    assert len(outcome.evaluation.unassigned) == 8


def test_a_two_second_budget_still_runs_the_staff_then_the_needed_reserve(tmp_path, monkeypatch):
    view = view_of(runtime_with(tmp_path, monkeypatch, orders(8)), {"kernel": {"time_limit_s": 2}})
    attempt, given = recorded(view)

    outcome = rounds(attempt, view.scoped("reserve-pool"))

    assert given == [1, 1]
    assert outcome.evaluation.unassigned == () and clones_in(outcome)
