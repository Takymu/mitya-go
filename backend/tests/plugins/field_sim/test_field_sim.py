"""Плагин field-sim в базе: загрузка по конфигу деплойера, факты через часы дня, ответ клиента, повтор и запись дня."""

import time
from dataclasses import replace
from itertools import pairwise
from types import MappingProxyType

import pytest
from planner.kernel.api import Arrival, StartPoint
from planner.kernel.changes import Block, CommandCall, Put
from planner.kernel.evaluation import Evaluation
from planner.kernel.messages import message
from planner.kernel.records import (
    FINISHED,
    DayState,
    Engineer,
    EngineerState,
    Order,
    Plan,
    Point,
    PositionFact,
    Route,
    StatusFact,
    Vehicle,
    Visit,
)
from planner.kernel.runtime import commands, day
from planner.kernel.runtime.commands import Rejected
from planner.kernel.runtime.view import RuntimeView
from planner.plugins.field_sim import jsonl
from planner.plugins.field_sim.jsonl import replay
from planner.plugins.field_sim.simulator import Settings, Times
from planner.plugins.engineer_link.systems import DeviceLink, link_id
from planner.plugins.field_sim.systems import answer_text, crews

from tests.kernel.fakes import FakeView
from tests.plugins.field_sim.kernel import (
    DAY,
    DISPATCHER,
    ORDERS,
    SOLVING,
    make_runtime,
    params,
    selected_plan,
    view_at,
)

PLUGINS = (*SOLVING, "field-sim")
ON = {"field-sim": {"enabled": True, "seed": 5, "max_delay_min": 0, "noise_m": 0}}
NOON = 12 * 3600
EVENING = 24 * 3600 - 1
STEPS = ("departed", "arrived", "started", "finished")


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    return make_runtime(tmp_path, monkeypatch, PLUGINS)


def facts_of(entry):
    return [change.record for change in entry.changes] if entry else []


def test_the_deployer_config_loads_the_plugin_as_a_field_events_provider(runtime):
    registry = runtime.registry(params(runtime).plugins)

    status = registry.statuses["field-sim"]

    assert status.enabled and "field-events" in status.manifest.provides
    assert registry.named("field-sources", "field-sim.simulator") is not None


def test_the_day_clock_puts_simulated_facts_of_the_selected_plan_into_the_day(runtime):
    plan = selected_plan(runtime, ON)

    morning = facts_of(day.pull_facts(view_at(runtime, plan, 0), 0, NOON))
    afternoon = facts_of(day.pull_facts(view_at(runtime, plan, NOON), NOON, EVENING))

    finished = {
        (fact.engineer_id, fact.order_id)
        for fact in morning
        if isinstance(fact, StatusFact) and fact.status == FINISHED
    }
    assert finished == {(engineer, order) for engineer, orders in plan.routes.items() for order in orders}
    assert {fact.carrier for fact in morning if isinstance(fact, PositionFact)} == {"person", "car"}
    assert all(0 <= fact.at_s < NOON for fact in morning) and afternoon == []
    state = day.state_at(runtime, DAY.id, NOON)
    assert [visit.order_id for visit in state.engineers["e1"].done] == list(plan.routes["e1"])
    assert all(visit.frozen for visit in view_at(runtime, plan, NOON).actual()["e1"].visits)


def test_tick_simulates_the_selected_plan_without_requesting_display_geometry(runtime, monkeypatch):
    selected_plan(runtime, ON)

    def display_only(view, mode, points):
        raise AssertionError("Simulation must not request display geometry")

    monkeypatch.setattr(RuntimeView, "path", display_only)
    later = replace(runtime, clock=lambda: "2026-10-19T12:00:00+03:00")

    assert commands.tick(later, {DAY.id: 0}) == {DAY.id: NOON}
    assert list(runtime.store.records(DAY.id).all(PositionFact))


def test_a_repeated_window_gives_the_same_facts(runtime):
    plan = selected_plan(runtime, ON)

    first = facts_of(day.pull_facts(view_at(runtime, plan, 0), 0, NOON))
    again = facts_of(day.pull_facts(view_at(runtime, plan, NOON), 0, NOON))

    assert [fact.id for fact in again] == [fact.id for fact in first]


def steps_of(runtime, engineer_id):
    return sorted(
        (fact.order_id, fact.status)
        for fact in runtime.store.records(DAY.id).all(StatusFact)
        if fact.engineer_id == engineer_id
    )


def every_step(plan, engineer_id):
    return sorted((order, step) for order in plan.routes[engineer_id] for step in STEPS)


def first_visit(runtime, plan):
    return view_at(runtime, plan, 0).evaluate(plan.routes).routes["e1"].visits[0]


def replanned(runtime, plan, at_s):
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=plan.params, base_id=plan.id, at_s=at_s)
    draft = day.commit(runtime, request, day.compute(runtime, request))
    day.select(runtime, DISPATCHER, draft.id)
    return runtime.store.records(DAY.id).get(Plan, draft.id)


def test_a_replan_in_the_middle_of_a_drive_lets_the_visit_go_on_to_its_finish(runtime):
    plan = selected_plan(runtime, ON)
    visit = first_visit(runtime, plan)
    driving = 30 * (visit.depart + visit.arrive)
    day.pull_facts(view_at(runtime, plan, 0), 0, driving)

    replan = replanned(runtime, plan, driving)
    day.pull_facts(view_at(runtime, replan, driving), driving, EVENING)

    assert steps_of(runtime, "e1") == every_step(plan, "e1")


def test_a_restart_in_the_middle_of_the_work_lets_the_visit_go_on_to_its_finish(runtime):
    plan = selected_plan(runtime, ON)
    working = 60 * first_visit(runtime, plan).start + 60
    day.pull_facts(view_at(runtime, plan, 0), 0, working)

    runtime.registry.cache_clear()
    day.pull_facts(view_at(runtime, plan, working), working, EVENING)

    assert steps_of(runtime, "e1") == every_step(plan, "e1")


def test_an_order_card_read_later_in_the_day_leaves_the_morning_to_the_day_clock(runtime):
    plan = selected_plan(runtime, ON)
    later = view_at(runtime, plan, NOON)
    later.explain(later.evaluate(plan.routes))

    day.pull_facts(view_at(runtime, plan, 0), 0, NOON)

    assert steps_of(runtime, "e1") == every_step(plan, "e1")


def customer_lines(runtime, plan, at_s):
    view = view_at(runtime, plan, at_s)
    lines = view.explain(view.evaluate(plan.routes))
    return {line.order_id: view.text(line.message) for line in lines if line.topic == "customer"}


def test_a_confirmation_the_customer_already_gave_stays_after_a_replan(runtime):
    calm = {"field-sim": {**ON["field-sim"], "seed": 1, "forgot_button": 0, "not_home": 0, "forgot_visit": 0}}
    plan = selected_plan(runtime, calm)
    moment = 60 * (first_visit(runtime, plan).start + 23)
    day.pull_facts(view_at(runtime, plan, 0), 0, moment)
    before = customer_lines(runtime, plan, moment)

    replan = replanned(runtime, plan, moment)
    day.pull_facts(view_at(runtime, replan, moment), moment, moment + 60)

    assert before["o3"].startswith("Клиент подтвердил визит")
    assert customer_lines(runtime, replan, moment) == before


def test_a_switched_off_simulator_stays_silent(runtime):
    plan = selected_plan(runtime)

    assert day.pull_facts(view_at(runtime, plan, 0), 0, EVENING) is None


def test_the_order_card_tells_how_the_customer_answered(runtime):
    settings = {"field-sim": {**ON["field-sim"], "not_home": 1.0, "forgot_button": 0, "forgot_visit": 0}}
    plan = selected_plan(runtime, settings)
    day.pull_facts(view_at(runtime, plan, 0), 0, NOON)
    view = view_at(runtime, plan, NOON)

    lines = [line for line in view.explain(view.evaluate(plan.routes)) if line.topic == "customer"]

    assert {line.order_id for line in lines} == {order.id for order in ORDERS}
    assert {view.text(line.message) for line in lines} == {"Клиента нет дома: инженер подождал 10 мин, визит прерван"}


def imported(runtime, files):
    runner = commands.operations(runtime)
    started = runner.start_import("field-sim.jsonl", files, DISPATCHER, DAY.id)
    deadline = time.monotonic() + 2
    while runner.get(started.id).state == "running" and time.monotonic() < deadline:
        time.sleep(0.005)
    return runner.get(started.id)


def test_a_recorded_day_replays_into_an_open_day_unchanged(tmp_path, monkeypatch, runtime):
    plan = selected_plan(runtime, ON)
    simulated = facts_of(day.pull_facts(view_at(runtime, plan, 0), 0, EVENING))
    exporter = runtime.registry(plan.params.plugins).named("exporters", "field-sim.jsonl")
    recorded = exporter.value(view_at(runtime, plan, EVENING).scoped("field-sim"))
    (tmp_path / "fresh").mkdir()
    fresh = make_runtime(tmp_path / "fresh", monkeypatch, PLUGINS)

    operation = imported(fresh, {recorded.filename: recorded.content})

    assert operation.state == "done"
    records = fresh.store.records(DAY.id)
    replayed = [*records.all(StatusFact), *records.all(PositionFact)]
    assert sorted(replayed, key=lambda fact: fact.id) == sorted(simulated, key=lambda fact: fact.id)
    assert recorded.media_type == "application/x-ndjson"


def test_a_bad_line_fails_the_replay_with_its_number(runtime):
    good = b'{"type":"status","engineer_id":"e1","order_id":"o1","status":"arrived","at_s":600}\n'
    bad = b'{"type":"position","engineer_id":"e1","at_s":300,"lat":95,"lon":37.7}\n'

    operation = imported(runtime, {"day.jsonl": good + b"\n" + bad})

    assert operation.state == "failed"
    assert operation.message == message("field-sim", "replay.bad-line", file="day.jsonl", line=3)


def test_the_car_parks_where_the_parking_model_puts_it(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, (*SOLVING, "parking", "field-sim"))
    plan = selected_plan(runtime, ON)
    view = view_at(runtime, plan, 0)
    first = view.evaluate(plan.routes).routes["e1"].visits[0]
    park = view.arrival("car", view.get(Order, first.order_id).point, first.arrive, 5).park

    facts = [fact for fact in facts_of(day.pull_facts(view, 0, EVENING)) if fact.engineer_id == "e1"]

    arrived = next(fact.at_s for fact in facts if isinstance(fact, StatusFact) and fact.status == "arrived")
    car = [
        fact.point
        for fact in facts
        if isinstance(fact, PositionFact) and fact.carrier == "car" and fact.at_s <= arrived
    ]
    assert park is not None and car[-1] == park


def visit(order_id, depart, arrive, frozen=False):
    return Visit(order_id, depart, arrive, arrive, arrive + 30, frozen=frozen)


def adapter_view(state, services, records=()):
    engineers = (Engineer("e1", "Иванов", "foot"), Engineer("e2", "Петров", "foot", vehicle_id="v1"))
    orders = tuple(Order(f"o{index}", Point(55.70 + index / 100, 37.70)) for index in range(1, 4))
    day_state = DayState("d1", 600, 0, (), MappingProxyType(state), 36000)
    return FakeView(records=(*engineers, *orders, Vehicle("v1", "car"), *records), day=day_state, services=services)


def straight(mode, points):
    return tuple(((a.lat, a.lon), (b.lat, b.lon)) for a, b in pairwise(points))


def test_every_visit_goes_from_the_start_of_the_day_with_the_steps_the_day_already_has():
    start = Point(55.0, 37.0)
    state = {"e1": EngineerState("e1", free_at=600, position=Point(55.705, 37.70))}
    steps = (
        StatusFact("e1", "o1", "departed", 31000),
        StatusFact("e1", "o1", "interrupted", 32000),
        StatusFact("e1", "o1", "departed", 32400),
        StatusFact("e1", "o1", "arrived", 32700),
    )
    view = adapter_view(state, {"path": straight, "start_point": lambda engineer: StartPoint(start)}, steps)
    route = Route("e1", (visit("o1", 540, 545, frozen=True), visit("o2", 600, 610)))

    found = crews(view, Evaluation(routes={"e1": route}), seed=0)

    assert [(leg.visit.order_id, dict(leg.reached)) for leg in found[0].legs] == [
        ("o1", {"departed": 32400, "arrived": 32700}),
        ("o2", {}),
    ]
    assert found[0].legs[0].path[0] == (start.lat, start.lon) and not found[0].car


def test_a_crew_in_a_fleet_car_gets_its_parking_spot_from_arrival():
    spot = Point(55.709, 37.70)
    services = {
        "path": straight,
        "start_point": lambda engineer: StartPoint(Point(55.70, 37.70)),
        "arrival": lambda mode, point, at, seed: Arrival(park=spot),
    }
    route = Route("e2", (visit("o1", 540, 545),))

    found = crews(adapter_view({}, services), Evaluation(routes={"e2": route}), seed=0)

    assert found[0].car and found[0].legs[0].park == (spot.lat, spot.lon)


def test_a_public_transport_crew_gets_the_trip_legs_without_external_shapes():
    asked = []

    def trip(capability, key, args):
        asked.append((capability, key, args["shapes"]))
        walk = {"mode": "walk", "path": [args["points"][0], (55.70, 37.71)], "text": {"params": {"minutes": 3}}}
        ride = {"mode": "bus", "path": [(55.70, 37.71), args["points"][1]], "text": {"params": {"wait": 6, "minutes": 9}}}
        return {"trips": [[walk, ride]]}

    services = {"start_point": lambda engineer: StartPoint(Point(55.70, 37.70)), "query": trip}
    view = adapter_view({}, services, (Engineer("e3", "Сидоров", "public"),))

    found = crews(view, Evaluation(routes={"e3": Route("e3", (visit("o1", 540, 558),))}), seed=0)

    assert asked == [("travel-time", "trip", False)]
    assert [(minutes, len(path)) for minutes, path in found[0].legs[0].phases] == [(3, 2), (6, 1), (9, 2)]
    assert found[0].legs[0].phases[1][1] == ((55.70, 37.71),)


@pytest.mark.parametrize(
    ("times", "now_s", "key"),
    [
        (Times("e1", "o1", 0, 600, 600, 900, None, "accepted", 300), 299, "answer.waiting"),
        (Times("e1", "o1", 0, 600, 600, 900, None, "accepted", 300), 300, "answer.accepted"),
        (Times("e1", "o1", 0, 600, 1200, 1200, None, "not-home"), 599, "answer.waiting"),
        (Times("e1", "o1", 0, 600, 1200, 1200, None, "not-home"), 1199, "answer.waiting"),
        (Times("e1", "o1", 0, 600, 1200, 1200, None, "not-home"), 1200, "answer.not-home"),
        (Times("e1", "o1", 0, 600, 900, 1200, None, "forgot-visit", None, 300), 600, "answer.forgot-visit"),
        (Times("e1", "o1", 0, 600, 600, 900, None, "forgot-button"), 600, "answer.forgot-button"),
    ],
)
def test_the_customer_answer_is_told_only_once_it_is_known(times, now_s, key):
    assert answer_text(times, now_s, Settings()).key == f"field-sim.{key}"


def test_a_replay_file_over_the_limit_is_refused(monkeypatch):
    monkeypatch.setattr(jsonl, "MAX_BYTES", 10)

    assert replay({"day.jsonl": b"x" * 11}, FakeView()) == Block(
        message("field-sim", "replay.too-large", file="day.jsonl", max_mb=64)
    )


def test_a_replay_line_with_a_colon_in_an_id_is_refused():
    line = b'{"type":"status","engineer_id":"e:1","order_id":"o1","status":"arrived","at_s":600}'

    assert replay({"day.jsonl": line}, FakeView()) == Block(
        message("field-sim", "replay.bad-line", file="day.jsonl", line=1)
    )


def known_day(*records):
    return FakeView(records=(Engineer("e1", "Иванов", "car"), Order("o1", Point(55.71, 37.70)), *records))


def test_a_replay_line_with_a_carrier_other_than_a_person_or_a_car_is_refused():
    line = b'{"type":"position","engineer_id":"e1","at_s":600,"lat":55.7,"lon":37.6,"carrier":"bike"}'

    assert replay({"day.jsonl": line}, known_day()) == Block(
        message("field-sim", "replay.bad-line", file="day.jsonl", line=1)
    )


@pytest.mark.parametrize(
    "line",
    [
        b'{"type":"position","engineer_id":"ghost","at_s":600,"lat":55.7,"lon":37.6}',
        b'{"type":"status","engineer_id":"ghost","order_id":"o1","status":"arrived","at_s":600}',
        b'{"type":"status","engineer_id":"e1","order_id":"nosuch","status":"arrived","at_s":600}',
    ],
)
def test_a_replay_line_about_an_engineer_or_an_order_outside_the_day_is_refused(line):
    assert replay({"day.jsonl": b"\n" + line}, known_day()) == Block(
        message("field-sim", "replay.unknown", file="day.jsonl", line=2)
    )


def test_a_replay_keeps_the_facts_the_day_already_has():
    live = PositionFact("e1", 36000, Point(55.75, 37.6), "person", "field-http.push")
    lines = (
        b'{"type":"position","engineer_id":"e1","at_s":36000,"lat":10.0,"lon":37.6,"source":"field-http.push"}\n'
        b'{"type":"position","engineer_id":"e1","at_s":36030,"lat":55.7,"lon":37.6}'
    )

    changes = replay({"day.jsonl": lines}, known_day(live))

    assert changes == [Put(PositionFact("e1", 36030, Point(55.7, 37.6), "person", "field-sim.jsonl"))]


def test_a_day_with_long_ids_and_sources_is_recorded_and_replayed():
    brigade = Engineer("brigade-" + "x" * 70, "Бригада", "car")
    facts = (
        StatusFact(brigade.id, "o1", "arrived", 600, "s" * 200),
        PositionFact(brigade.id, 600, Point(55.7, 37.6), "car", "s" * 200),
    )

    recorded = jsonl.record(known_day(brigade, *facts))

    assert replay({recorded.filename: recorded.content}, known_day(brigade)) == [*map(Put, facts)]


LINKED = (*PLUGINS, "field-http", "engineer-link")


def engineers_in(entry):
    return {fact.engineer_id for fact in facts_of(entry)}


def link_e1(runtime):
    device = DeviceLink(link_id(DAY.id, "e1"), "phone-1", "0" * 64, "2026-10-19T07:00:00+03:00", DAY.id, "e1")
    runtime.store.apply(DAY.id, DISPATCHER, "engineer-link.issue", [Put(device)], "2026-10-19T07:00:00+03:00")


def switch(runtime, name):
    call = CommandCall(name=f"field-sim.{name}", day_id=DAY.id, request_id=name)
    return commands.execute(runtime, call, DISPATCHER)


def selected(runtime, plan):
    return runtime.store.records(DAY.id).get(Plan, plan.id)


def force_not_home(runtime, order_id, off=False):
    args = {"order_id": order_id, **({"off": True} if off else {})}
    call = CommandCall(name="field-sim.not-home", day_id=DAY.id, request_id=f"not-home:{order_id}:{off}", args=args)
    return commands.execute(runtime, call, DISPATCHER)


def not_home_facts(facts, order_id):
    return [fact for fact in facts if isinstance(fact, StatusFact) and fact.order_id == order_id]


def test_the_simulator_never_moves_an_engineer_with_an_issued_link(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, LINKED)
    plan = selected_plan(runtime, ON)
    link_e1(runtime)

    found = engineers_in(day.pull_facts(view_at(runtime, plan, 0), 0, NOON))

    assert found == {"e2"}
    assert commands.ask(runtime, "field-sim.driven", {"day_id": DAY.id}, DISPATCHER) == ["e2"]


def test_a_forced_customer_absence_interrupts_one_visit_and_the_others_stay(runtime):
    settings = {"field-sim": {**ON["field-sim"], "not_home": 0, "forgot_button": 0, "forgot_visit": 0}}
    plan = selected_plan(runtime, settings)
    chosen = first_visit(runtime, plan)
    others = [order for engineer, orders in plan.routes.items() for order in orders if order != chosen.order_id]

    committed = force_not_home(runtime, chosen.order_id)
    facts = facts_of(day.pull_facts(view_at(runtime, plan, 0), 0, EVENING))

    assert committed.result is not None
    assert [(fact.status, fact.at_s) for fact in not_home_facts(facts, chosen.order_id)] == [
        ("departed", 60 * chosen.depart),
        ("arrived", 60 * chosen.arrive),
        ("interrupted", 60 * (chosen.arrive + 10)),
    ]
    assert sorted((fact.order_id, fact.status) for fact in facts if isinstance(fact, StatusFact) and fact.order_id in others) == sorted(
        (order, step) for order in others for step in STEPS
    )
    assert customer_lines(runtime, plan, EVENING)[chosen.order_id] == (
        "Клиента нет дома: инженер подождал 10 мин, визит прерван"
    )


def test_forcing_an_unknown_order_is_refused(runtime):
    call = CommandCall(
        name="field-sim.not-home",
        day_id=DAY.id,
        request_id="not-home:missing",
        args={"order_id": "missing"},
    )

    refused = commands.execute(runtime, call, DISPATCHER)

    assert refused == Rejected(reasons=(message("field-sim", "not-home.unknown", order="missing"),))


def test_clearing_the_forced_absence_returns_the_day_to_the_seed(runtime):
    settings = {"field-sim": {**ON["field-sim"], "not_home": 0, "forgot_button": 0, "forgot_visit": 0}}
    plan = selected_plan(runtime, settings)
    chosen = first_visit(runtime, plan)
    force_not_home(runtime, chosen.order_id)
    force_not_home(runtime, chosen.order_id, off=True)
    facts = facts_of(day.pull_facts(view_at(runtime, plan, 0), 0, EVENING))

    assert "interrupted" not in [fact.status for fact in not_home_facts(facts, chosen.order_id)]
    assert sorted((fact.order_id, fact.status) for fact in facts if isinstance(fact, StatusFact)) == every_step_all(plan)


def every_step_all(plan):
    return sorted((order, step) for orders in plan.routes.values() for order in orders for step in STEPS)


def test_the_day_switch_connects_and_disconnects_the_unlinked_engineers(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, LINKED)
    plan = selected_plan(runtime)
    link_e1(runtime)
    assert commands.ask(runtime, "field-sim.driven", {"day_id": DAY.id}, DISPATCHER) == []

    switch(runtime, "connect")
    connected = selected(runtime, plan)

    assert commands.ask(runtime, "field-sim.driven", {"day_id": DAY.id}, DISPATCHER) == ["e2"]
    assert engineers_in(day.pull_facts(view_at(runtime, connected, 0), 0, NOON)) == {"e2"}

    switch(runtime, "disconnect")

    assert day.pull_facts(view_at(runtime, selected(runtime, plan), NOON), NOON, EVENING) is None


def test_enabled_state_survives_when_every_engineer_has_a_phone_link(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, LINKED)
    plan = selected_plan(runtime)
    for engineer_id in plan.routes:
        device = DeviceLink(link_id(DAY.id, engineer_id), f"phone-{engineer_id}", "0" * 64, "2026-10-19T07:00:00+03:00", DAY.id, engineer_id)
        runtime.store.apply(DAY.id, DISPATCHER, "engineer-link.issue", [Put(device)], "2026-10-19T07:00:00+03:00")

    switch(runtime, "connect")

    assert commands.ask(runtime, "field-sim.driven", {"day_id": DAY.id}, DISPATCHER) == []
    assert commands.ask(runtime, "field-sim.enabled", {"day_id": DAY.id}, DISPATCHER) is True

    switch(runtime, "disconnect")

    assert commands.ask(runtime, "field-sim.enabled", {"day_id": DAY.id}, DISPATCHER) is False


def test_reconnecting_after_the_cached_finish_rebuilds_unrecorded_stages(runtime):
    plan = selected_plan(runtime, ON)
    visit = first_visit(runtime, plan)
    working = visit.start * 60 + 60
    resumed = visit.finish * 60 + 60
    day.pull_facts(view_at(runtime, plan, 0), 0, working)
    before = tuple(runtime.store.records(DAY.id).all(StatusFact))

    switch(runtime, "disconnect")
    assert day.pull_facts(view_at(runtime, selected(runtime, plan), working), working, resumed) is None
    switch(runtime, "connect")
    day.pull_facts(view_at(runtime, selected(runtime, plan), resumed), resumed, EVENING)

    facts = runtime.store.records(DAY.id).all(StatusFact)
    assert steps_of(runtime, "e1") == every_step(plan, "e1")
    assert all(fact in facts for fact in before)
    finished = next(fact for fact in facts if fact.order_id == visit.order_id and fact.status == FINISHED)
    assert finished.at_s >= resumed


def test_emergency_dispatch_positions_keep_their_carrier_when_recorded_and_replayed():
    fact = PositionFact("e1", 600, Point(55.7, 37.6), "emergency-dispatch", "emergency-dispatch")

    recorded = jsonl.record(known_day(fact))

    assert replay({recorded.filename: recorded.content}, known_day()) == [Put(fact)]
