import math
from dataclasses import replace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from planner.kernel import KERNEL
from planner.kernel.changes import CommandCall
from planner.kernel.messages import message
from planner.kernel.records import Day, Plan, Point, PositionFact, StatusFact
from planner.kernel.runtime import commands, http
from planner.kernel.runtime.commands import Rejected, execute, tick
from tests.kernel.runtime import test_end_to_end as end_to_end
from tests.kernel.runtime.world import DAY, DISPATCHER, PLAN

runtime = end_to_end.runtime

TEN = "2026-10-19T10:00:00+03:00"
FIVE_PAST_TEN = "2026-10-19T10:05:00+03:00"
SELECTED = replace(PLAN, status="selected")
OFFICE = Point(55.75, 37.6)


@pytest.fixture
def seen(world):
    asked = []

    def source(since_s, until_s, view):
        asked.append((since_s, until_s, view.plan.id, view.day.at))
        return [PositionFact("e1", since_s, OFFICE), PositionFact("e1", until_s - 1, OFFICE)]

    world.add("field-sources", "sim.field", source)
    world.clock = TEN
    return asked


def facts(world):
    entries = [entry for entry in world.store.journal(DAY.id) if entry.action == "kernel.facts"]
    return [[change.record.id for change in entry.changes] for entry in entries]


def test_ticks_pull_the_field_facts_of_the_selected_plan_up_to_the_day_clock(world, seen):
    world.store.put(DAY.id, SELECTED)

    since = tick(world.runtime, {})
    world.clock = FIVE_PAST_TEN
    since = tick(world.runtime, since)

    pulled = facts(world)
    assert since == {DAY.id: 36300}
    assert seen == [(0, 36000, PLAN.id, 0), (36000, 36300, PLAN.id, 600)]
    assert pulled == [["e1:person:0", "e1:person:35999"], ["e1:person:36000", "e1:person:36299"]]
    assert world.store.saved == 2


def test_the_first_tick_starts_after_the_last_fact_already_in_the_day(world, seen):
    world.store.put(DAY.id, SELECTED, PositionFact("e1", 30000, OFFICE))

    tick(world.runtime, {})

    assert seen == [(30001, 36000, PLAN.id, 500)]


@pytest.mark.parametrize(
    "case", ["no selected plan", "another date", "a later run"]
)
def test_a_day_that_is_not_todays_running_plan_gets_no_facts(world, seen, case):
    if case != "no selected plan":
        world.store.put(DAY.id, SELECTED)
    if case == "another date":
        world.clock = "2026-10-20T10:00:00+03:00"
    if case == "a later run":
        world.store.day_list = (DAY, Day(id="d2", date=DAY.date, run_of=DAY.id))

    since = tick(world.runtime, {})

    assert since == {} and seen == [] and world.store.journal(DAY.id) == ()


def test_a_tick_without_a_field_source_writes_nothing_and_does_not_save(world):
    world.store.put(DAY.id, SELECTED)
    world.clock = TEN

    tick(world.runtime, {})

    assert world.store.journal(DAY.id) == () and world.store.saved == 0
    assert world.store.records(DAY.id).all(Plan) == (SELECTED,)


def test_a_tick_keeps_only_the_field_facts_inside_its_window_and_on_the_globe(world):
    world.store.put(DAY.id, SELECTED)
    world.clock = TEN
    wrong = [PositionFact("e1", 100, Point(math.nan, 37.6)), StatusFact("e1", "o1", "started", 90000)]
    world.add("field-sources", "sim.field", lambda since_s, until_s, view: [*wrong, PositionFact("e1", 200, OFFICE)])

    tick(world.runtime, {})

    assert facts(world) == [["e1:person:200"]]


def clock(at_s, request_id="k1"):
    return CommandCall(name="kernel.clock", day_id=DAY.id, request_id=request_id, args={"at_s": at_s})


def test_execution_clock_advances_and_freezes_at_its_effective_time(world):
    execute(world.runtime, clock(30000), DISPATCHER)
    start = clock(30000, "running").model_copy(update={"args": {"at_s": 30000, "running": True}})
    execute(world.runtime, start, DISPATCHER)
    world.clock = "2026-10-19T08:05:00+03:00"
    current = world.store.records(DAY.id).get(Day, DAY.id)
    assert commands.clock_s(world.runtime, current) == 30300
    refused = execute(world.runtime, clock(30100, "back"), DISPATCHER)
    assert isinstance(refused, Rejected)
    stop = clock(0, "freeze").model_copy(update={"args": {"running": False}})
    execute(world.runtime, stop, DISPATCHER)
    world.clock = "2026-10-19T08:10:00+03:00"
    current = world.store.records(DAY.id).get(Day, DAY.id)
    assert current.fields == {"clock_s": 30300}
    assert commands.clock_s(world.runtime, current) == 30300


def test_execution_clock_stops_at_the_end_of_a_historical_day(world):
    execute(world.runtime, clock(86390), DISPATCHER)
    start = clock(86390, "running").model_copy(update={"args": {"at_s": 86390, "running": True}})
    execute(world.runtime, start, DISPATCHER)
    world.clock = "2026-10-20T08:05:00+03:00"
    current = world.store.records(DAY.id).get(Day, DAY.id)
    assert commands.clock_s(world.runtime, current) == 86399


def test_the_simulation_clock_set_by_a_command_is_the_day_clock(runtime):
    app = FastAPI()
    app.include_router(http.router(runtime, commands.operations(runtime)))
    client = TestClient(app, headers={"X-Session": "s1"})
    before = client.post("/api/queries/kernel.day", json={"day_id": DAY.id}).json()

    response = client.post("/api/commands", content=clock(45000).model_dump_json())

    after = client.post("/api/queries/kernel.day", json={"day_id": DAY.id}).json()
    assert response.status_code == 200
    assert (before["clock_s"], after["clock_s"]) == (8 * 3600, 45000)


def test_a_restart_of_a_day_with_a_simulation_clock_opens_a_run_on_the_real_clock(runtime):
    app = FastAPI()
    app.include_router(http.router(runtime, commands.operations(runtime)))
    client = TestClient(app, headers={"X-Session": "s1"})
    client.post("/api/commands", content=clock(45000).model_dump_json())
    restart = {"name": "kernel.restart", "day_id": DAY.id, "request_id": "r1"}
    run_id = client.post("/api/commands", json=restart).json()["day_id"]

    shown = client.post("/api/queries/kernel.day", json={"day_id": run_id}).json()
    morning = {"name": "kernel.clock", "day_id": run_id, "request_id": "k2", "args": {"at_s": 28800}}

    assert shown["clock_s"] == 8 * 3600
    assert client.post("/api/commands", json=morning).status_code == 200


def test_a_move_on_a_day_with_a_simulation_clock_is_protected_at_the_simulation_minute(world):
    world.command("edit.move", lambda args, view: [])
    execute(world.runtime, clock(45000), DISPATCHER)
    move = CommandCall(name="edit.move", plan_id=PLAN.id, expected_version=PLAN.version, at=700, request_id="m1")

    execute(world.runtime, move, DISPATCHER)

    assert world.states[-1] == 45000


def test_the_day_clock_tick_stops_at_the_simulation_clock(world, seen):
    world.store.put(DAY.id, SELECTED)
    execute(world.runtime, clock(30000), DISPATCHER)

    tick(world.runtime, {})

    assert seen == [(0, 30000, PLAN.id, 0)]


def test_the_tick_follows_a_simulation_clock_on_a_day_dated_another_date(world, seen):
    world.store.put(DAY.id, SELECTED)
    execute(world.runtime, clock(30000), DISPATCHER)
    world.clock = "2026-10-20T10:00:00+03:00"

    since = tick(world.runtime, {})

    assert since == {DAY.id: 30000} and seen == [(0, 30000, PLAN.id, 0)]


def test_a_simulated_run_with_a_successor_gets_no_facts(world, seen):
    world.store.put(DAY.id, SELECTED)
    execute(world.runtime, clock(30000), DISPATCHER)
    world.store.day_list = (*world.store.day_list, Day(id="d2", date=DAY.date, run_of=DAY.id))
    world.clock = "2026-10-20T10:00:00+03:00"

    assert tick(world.runtime, {}) == {} and seen == []


def test_the_simulation_clock_does_not_go_back(world):
    execute(world.runtime, clock(45000), DISPATCHER)

    refused = execute(world.runtime, clock(44999, "k2"), DISPATCHER)

    assert refused == Rejected(reasons=(message(KERNEL, "clock.back", at=749, clock=750),))
    assert world.store.records(DAY.id).get(Day, DAY.id).fields == {"clock_s": 45000}


@pytest.mark.parametrize("at_s", [-1, 86400, "noon", None])
def test_a_simulation_clock_outside_the_day_is_rejected(world, at_s):
    refused = execute(world.runtime, clock(at_s), DISPATCHER)

    assert refused.reasons[0].key == "kernel.request.invalid"
    assert world.store.journal(DAY.id) == ()
