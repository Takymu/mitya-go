import sys
from dataclasses import replace

import pytest
from planner.kernel.changes import Block
from planner.kernel.records import (
    ENGINEER_UNAVAILABLE,
    ORDER_ADDED,
    Engineer,
    Event,
    Order,
    Point,
)
from planner.kernel.runtime import day
from planner.kernel.runtime.view import open_view

from tests.plugins.emergency_reserve.kernel import (
    DAY,
    DISPATCHER,
    compute,
    make_runtime,
    module,
    params,
    view_of,
)

NEAR = {"lat": 55.75, "lon": 37.60}
FAR = {"lat": 55.85, "lon": 37.60}
RESCUE = ["emergency", "local"]
ENGINEERS = (
    Engineer(id="e1", name="Иванов", mode="car", fields={"skills": RESCUE, "start": NEAR}),
    Engineer(id="e2", name="Петров", mode="car", fields={"skills": RESCUE, "start": FAR}),
    Engineer(id="e3", name="Сидоров", mode="car", fields={"skills": ["local"], "start": NEAR}),
)
ORDERS = (
    *(Order(id=f"o{i}", point=Point(55.75 + i / 200, 37.60), fields={"skill": "local"}) for i in range(1, 6)),
    Order(id="s1", point=Point(55.76, 37.61), fields={"skill": "emergency", "priority": "urgent"}),
)


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    return make_runtime(tmp_path, monkeypatch, ("emergency-reserve",), ENGINEERS, ORDERS)


def reserve(**settings):
    return {"emergency-reserve": settings}


def routes(outcome):
    return {engineer: tuple(v.order_id for v in route.visits) for engineer, route in outcome.evaluation.routes.items()}


TEXTS = {"type": "array", "items": {"type": "string"}}
TEAM_SKILLS = module("toy-skills", lambda api: None, fields={"engineer": {"skills": TEXTS}})


def test_the_reserve_shares_the_skills_field_with_the_team_plugins(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, TEAM_SKILLS.__name__, TEAM_SKILLS)
    runtime = make_runtime(tmp_path, monkeypatch, ("toy-skills", "emergency-reserve"), ENGINEERS, ORDERS)

    status = runtime.registry(runtime.deployer.plugins).statuses["emergency-reserve"]

    assert status.enabled, status.reasons


def test_without_a_mode_the_nearest_rescue_car_takes_ordinary_orders(runtime):
    outcome = compute(runtime)

    assert routes(outcome)["e1"] == ("s1", "o1", "o2")


def test_the_whole_reserve_takes_only_emergencies_and_costs_no_emergency(runtime):
    outcome = compute(runtime, reserve(mode="full"))

    assert routes(outcome)["e1"] == ("s1",)
    assert outcome.evaluation.unassigned == () and outcome.evaluation.violations == ()


def replanned(runtime, settings, *added):
    events = tuple(Event(id=f"ev-{order.id}", at=720, kind=ORDER_ADDED, data={"order_id": order.id}) for order in added)
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params(runtime, settings), events=events)
    return day.compute(runtime, request)


NEAR_THE_FAR_BASE = tuple(
    Order(id=f"n{i}", point=Point(55.85, 37.60 + i / 500), fields={"skill": "local"}) for i in range(1, 7)
)
SOS = Order(id="s2", point=Point(55.77, 37.61), fields={"skill": "emergency", "priority": "urgent"})


def test_orders_that_arrive_during_the_day_do_not_move_the_reserve(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, ("emergency-reserve",), ENGINEERS, (*ORDERS, *NEAR_THE_FAR_BASE))

    outcome = replanned(runtime, reserve(mode="full"), *NEAR_THE_FAR_BASE)

    assert routes(outcome)["e1"] == ("s1",)


def test_an_emergency_that_arrives_during_the_day_goes_to_the_reserve(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, ("emergency-reserve",), ENGINEERS, (*ORDERS, SOS))

    outcome = replanned(runtime, reserve(mode="full"), SOS)

    assert routes(outcome)["e1"] == ("s1", "s2")


def test_a_reserve_engineer_who_leaves_the_day_is_replaced_by_the_next_nearest(runtime):
    settings = reserve(mode="full")
    gone = Event(id="ev-e1", at=720, kind=ENGINEER_UNAVAILABLE, data={"engineer_id": "e1"})
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params(runtime, settings), events=(gone,))

    outcome = day.compute(runtime, request)
    assert runtime.store.records(DAY.id).get(Event, gone.id) is None
    day.commit(runtime, request, outcome)
    assert runtime.store.records(DAY.id).get(Event, gone.id) == gone
    view = open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, 720 * 60), params(runtime, settings), None)
    held = {line.engineer_id for line in view.explain(outcome.evaluation) if line.message.key.endswith(".held")}

    assert routes(outcome)["e2"] == ("s1",)
    assert held == {"e2"}


def test_a_senior_takes_ordinary_work_up_to_the_ceiling_and_every_emergency(runtime):
    outcome = compute(runtime, reserve(mode="partial", load_cap_min=60))

    assert routes(outcome)["e1"] == ("s1", "o1")
    assert outcome.evaluation.violations == ()


def texts(outcome, runtime, settings, engineer_id):
    view = view_of(runtime, settings, plan=outcome.plan)
    return [view.text(line.message) for line in view.explain(outcome.evaluation) if line.engineer_id == engineer_id]


def test_a_senior_line_promises_only_the_ceiling_of_ordinary_work_not_free_time(runtime):
    settings = reserve(mode="partial", load_cap_min=60)

    outcome = compute(runtime, settings)

    assert texts(outcome, runtime, settings, "e1") == ["Старший инженер: обычных работ не больше 60 мин"]


SHIFT = {"shift_start": 600, "shift_end": 1200}


def test_the_time_margin_shortens_the_ordinary_work_of_a_senior_within_his_shift(tmp_path, monkeypatch):
    shifted = (replace(ENGINEERS[0], fields={**ENGINEERS[0].fields, **SHIFT}), *ENGINEERS[1:])
    runtime = make_runtime(tmp_path, monkeypatch, ("emergency-reserve",), shifted, ORDERS)

    outcome = compute(runtime, reserve(mode="partial", margin_min=510))

    assert routes(outcome)["e1"] == ("s1", "o1")


def test_an_engineer_off_duty_for_part_of_the_emergency_hours_is_not_held(tmp_path, monkeypatch):
    late = (replace(ENGINEERS[0], fields={**ENGINEERS[0].fields, "shift_start": 840}), *ENGINEERS[1:])
    runtime = make_runtime(tmp_path, monkeypatch, ("emergency-reserve",), late, ORDERS)

    outcome = compute(runtime, reserve(mode="full"))

    assert routes(outcome)["e2"] == ()
    assert "o1" in routes(outcome)["e1"]


def lines(outcome, runtime, settings):
    view = view_of(runtime, settings, plan=outcome.plan)
    return {(line.engineer_id, line.message.key): line.message.params for line in view.explain(outcome.evaluation)}


def metrics(outcome):
    return {metric.key: metric.value for metric in outcome.evaluation.metrics}


def test_the_reserve_is_explained_on_the_route_and_counted_in_the_metrics(runtime):
    settings = reserve(mode="full")
    outcome = compute(runtime, settings)

    assert (("e1", "emergency-reserve.held")) in lines(outcome, runtime, settings)
    assert metrics(outcome)["emergency-reserve.count"] == 1
    assert 0 < metrics(outcome)["emergency-reserve.reach-max"] <= 10


TARGET_TEAM = (
    *ENGINEERS,
    Engineer(id="e4", name="Орлов", mode="foot", fields={"skills": RESCUE, "start": NEAR}),
    Engineer(id="e5", name="Зуев", mode="car", fields={"skills": RESCUE, "start": {"lat": 55.755, "lon": 37.60}}),
)


@pytest.fixture
def team(tmp_path, monkeypatch):
    return make_runtime(tmp_path, monkeypatch, ("emergency-reserve",), TARGET_TEAM, ORDERS)


def test_the_target_holds_the_fewest_reachable_engineers_and_gives_the_margin_to_the_next(team):
    settings = reserve(mode="target", target_min=10, share=0.6)
    outcome = compute(team, settings)
    found = lines(outcome, team, settings)

    plan_line = found[None, "emergency-reserve.target"]
    assert ("e5", "emergency-reserve.held") in found and routes(outcome)["e5"] == ()
    assert plan_line["count"] == 1 and plan_line["share"] >= 60 and plan_line["margin"] > 0
    assert found["e1", "emergency-reserve.partial"] == {"cap": 1440 - plan_line["margin"]}
    assert ("e4", "emergency-reserve.partial") not in found


def test_the_target_line_says_how_much_ordinary_work_the_seniors_give_up(team):
    settings = reserve(mode="target", target_min=10, share=0.6)

    outcome = compute(team, settings)

    expected = "Цель 10 мин: инженеров в резерве 1, в пределах цели 71% аварий, у старших обычных работ меньше на 74 мин"
    assert texts(outcome, team, settings, None) == [expected]


def test_a_stricter_share_holds_more_engineers_and_says_who_lacks_the_margin(team):
    settings = reserve(mode="target", target_min=10, share=0.9)
    outcome = compute(team, settings)
    found = lines(outcome, team, settings)

    assert found[None, "emergency-reserve.target"]["count"] == 2
    assert (None, "emergency-reserve.margin-missing") in found
    assert {routes(outcome)["e1"], routes(outcome)["e5"]} == {("s1",), ()}


@pytest.mark.parametrize("per_day", [1e308, float("inf")])
def test_an_emergency_rate_beyond_one_a_minute_is_refused_before_the_calculation(team, per_day):
    assert isinstance(params(team, reserve(mode="target", per_day=per_day)), Block)


def test_an_unreachable_target_holds_nobody_and_names_the_best_share(team):
    settings = reserve(mode="target", target_min=1)
    outcome = compute(team, settings)

    assert lines(outcome, team, settings)[None, "emergency-reserve.unreachable"] == {"target": 1, "best": 17}
    assert routes(outcome)["e1"] == ("s1", "o1", "o2")


def written(runtime, settings):
    """План записан: маршруты плана и оценка по виду записанного плана."""
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params(runtime, settings))
    plan = day.commit(runtime, request, day.compute(runtime, request))
    return plan.routes, view_of(runtime, settings, plan=plan).evaluate(plan.routes)


def test_synthetic_engineers_of_the_pool_are_never_held_so_the_written_plan_keeps_the_reserve(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, ("emergency-reserve", "reserve-pool"), ENGINEERS, ORDERS)

    planned, evaluation = written(runtime, reserve(mode="full"))

    assert planned["e1"] == ("s1",)
    assert evaluation.violations == ()


@pytest.mark.slow
def test_with_ortools_the_whole_reserve_takes_only_emergencies_and_every_emergency_is_placed(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, ("emergency-reserve",), ENGINEERS, ORDERS, "engine-ortools")

    outcome = compute(runtime, reserve(mode="full"))

    assert set(routes(outcome)["e1"]) <= {"s1"}
    assert outcome.evaluation.unassigned == () and outcome.evaluation.violations == ()
