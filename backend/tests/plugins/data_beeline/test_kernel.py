import sys
import time
from functools import cache
from dataclasses import replace

import pytest
from planner.kernel.changes import Actor, CommandCall, Committed, Put
from planner.kernel.messages import message
from planner.kernel.records import Day, Engineer, Event, Order, Plan
from planner.kernel.runtime import commands, day, loader
from planner.kernel.runtime.commands import Rejected, clock_s
from planner.kernel.runtime.day import CLOCK_FIELD
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime
from planner.kernel.settings import Layer
from planner.plugins.data_beeline.records import DaySource

from tests.kernel.runtime.test_end_to_end import TOYS, StraightLine, module
from tests.plugins.data_beeline.test_beeline import export_files
from tests.plugins.data_beeline.test_scenario import DATA

CLOCK = "2026-10-19T08:00:00+03:00"
DISPATCHER = Actor(kind="session", id="s1")
MODES = ("car", "foot", "bike", "public")
ROADS = module(
    "toy-roads",
    lambda api: [api.add("travel-time", StraightLine(), key=mode) for mode in MODES],
    provides=tuple(f"travel-time:{mode}" for mode in MODES),
)
PLUGINS = ("data-beeline", "toy-start", "toy-roads", "toy-duration", "toy-coverage", "toy-engine", "engine-baseline")


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    for plugin in (*TOYS, ROADS):
        monkeypatch.setitem(sys.modules, plugin.__name__, plugin)
    deployer = Layer(name="deployer", plugins=PLUGINS)
    registry = cache(lambda plugins: loader.load(plugins, deployer, DATA, tmp_path / "cache"))
    store = open_store(tmp_path / "store", registry(PLUGINS).record_types())
    return Runtime(store=store, registry=registry, deployer=deployer, clock=lambda: CLOCK)


def finished(runner, operation_id):
    deadline = time.monotonic() + 5
    while runner.get(operation_id).state == "running" and time.monotonic() < deadline:
        time.sleep(0.005)
    return runner.get(operation_id)


def test_a_builtin_day_imported_through_the_kernel_is_planned_and_takes_a_preset(runtime):
    runner = commands.operations(runtime)

    done = finished(
        runner, runner.start_import("data-beeline.scenario-json", {"stage2-demo": b""}, DISPATCHER, None).id
    )
    [today] = runtime.store.days()
    records = runtime.store.records(today.id)
    request = day.PlanRequest(day_id=today.id, actor=DISPATCHER, params=day.params_for(runtime, ()))
    outcome = day.compute(runtime, request)
    fired = commands.execute(
        runtime,
        CommandCall(name="data-beeline.fire-preset", args={"index": 0}, day_id=today.id, request_id="r1"),
        DISPATCHER,
    )

    assert done.state == "done", done.message
    assert (today.date, today.folder, today.title) == (
        "2026-08-18",
        "Восток",
        "Второй этап · аварии и восстановление заявок",
    )
    assert {order.id for order in records.all(Order)} == {"S-A", "S-B", "S-C"}
    assert {engineer.id for engineer in records.all(Engineer)} == {"S-LEAD", "S-CONNECT"}
    assert records.get(DaySource, today.id).date == "2026-08-18"
    assert sorted(order for route in outcome.plan.routes.values() for order in route) == ["S-A", "S-B", "S-C"]
    assert isinstance(fired, Committed)
    assert runtime.store.records(today.id).get(Event, "data-beeline.preset-0").data == {"order_id": "S-U1"}
    assert runtime.store.records(today.id).get(Order, "S-U1") is not None


def test_a_builtin_demo_imported_through_the_kernel_keeps_its_date_and_section(runtime):
    runner = commands.operations(runtime)

    done = finished(runner, runner.start_import("data-beeline.scenario-json", {"demo": b""}, DISPATCHER, None).id)

    [today] = runtime.store.days()
    assert done.state == "done", done.message
    assert (today.date, today.folder) == ("2026-08-17", "Восток")


def test_day_metadata_persists_and_undo_redo_preserve_the_simulation_clock(runtime, tmp_path):
    runner = commands.operations(runtime)
    finished(runner, runner.start_import("data-beeline.scenario-json", {"demo": b""}, DISPATCHER, None).id)
    [today] = runtime.store.days()
    clock = CommandCall(name="kernel.clock", day_id=today.id, request_id="clock", args={"at_s": 45000})
    changed = CommandCall(
        name="data-beeline.update-day", day_id=today.id, request_id="metadata",
        args={"title": "Новый день", "date": "2026-10-20"},
    )

    assert isinstance(commands.execute(runtime, clock, DISPATCHER), Committed)
    assert isinstance(commands.execute(runtime, changed, DISPATCHER), Committed)
    assert (runtime.store.days()[0].title, runtime.store.days()[0].date, runtime.store.days()[0].fields[CLOCK_FIELD]) == (
        "Новый день", "2026-10-20", 45000
    )
    runtime.store.close()
    reopened = open_store(tmp_path / "store", runtime.registry(PLUGINS).record_types())
    current = replace(runtime, store=reopened)
    try:
        assert (reopened.days()[0].title, reopened.days()[0].date) == ("Новый день", "2026-10-20")
        for command_name, request_id, title, date in (
            ("kernel.undo", "undo", today.title, today.date),
            ("kernel.redo", "redo", "Новый день", "2026-10-20"),
        ):
            result = commands.execute(
                current, CommandCall(name=command_name, day_id=today.id, request_id=request_id), DISPATCHER
            )
            assert isinstance(result, Committed)
            stored = reopened.records(today.id).get(Day, today.id)
            assert (stored.title, stored.date, stored.fields[CLOCK_FIELD]) == (title, date, 45000)
    finally:
        reopened.close()


def test_day_date_switches_the_live_clock_rules_without_an_explicit_simulation_clock(runtime):
    day_id = "unclocked-day"
    runtime.store.apply(day_id, Actor(kind="kernel", id="initial"), "kernel.day", (Put(Day(day_id, "2026-10-20")),), CLOCK)

    def set_date(value, request_id):
        return commands.execute(
            runtime,
            CommandCall(name="data-beeline.update-day", day_id=day_id, request_id=request_id, args={"date": value}),
            DISPATCHER,
        )

    def shown_clock():
        return clock_s(runtime, runtime.store.records(day_id).get(Day, day_id))

    assert shown_clock() == 0
    assert isinstance(set_date("2026-10-19", "today"), Committed)
    assert shown_clock() == 8 * 3600
    assert isinstance(commands.execute(runtime, CommandCall(name="kernel.undo", day_id=day_id, request_id="undo"), DISPATCHER), Committed)
    assert shown_clock() == 0
    assert isinstance(commands.execute(runtime, CommandCall(name="kernel.redo", day_id=day_id, request_id="redo"), DISPATCHER), Committed)
    assert shown_clock() == 8 * 3600
    assert isinstance(set_date("2026-10-18", "past"), Committed)
    assert shown_clock() == 24 * 3600 - 1


def test_a_new_order_command_is_available_through_the_kernel(runtime):
    runner = commands.operations(runtime)
    finished(runner, runner.start_import("data-beeline.scenario-json", {"demo": b""}, DISPATCHER, None).id)
    [today] = runtime.store.days()
    args = {
        "event_id": "ui.new.NEW-100",
        "at": 750,
        "order": {
            "id": "NEW-100", "address": "Новая улица, 1", "lat": 55.75, "lon": 37.62,
            "geocode_quality": "manual", "skill": "local", "duration_min": 45,
            "window_start": "12:00", "window_end": "14:00",
        },
    }

    result = call(runtime, "add-order", args, today.id)
    records = runtime.store.records(today.id)

    assert isinstance(result, Committed)
    assert records.get(Order, "NEW-100") is not None
    assert records.get(Event, "ui.new.NEW-100") == Event(
        "ui.new.NEW-100", 750, "order-added", {"order_id": "NEW-100"}
    )


@pytest.mark.parametrize(
    ("importer", "files"),
    [
        ("scenario-json", {"demo": b""}),
        ("scenario-json", {"uploaded.json": (DATA / "scenarios" / "demo.json").read_bytes()}),
        ("beeline-csv", export_files("vostok")),
    ],
    ids=["builtin", "uploaded-json", "csv"],
)
def test_imported_day_starts_at_zero(runtime, importer, files):
    runner = commands.operations(runtime)

    done = finished(runner, runner.start_import(f"data-beeline.{importer}", files, DISPATCHER, None).id)

    assert done.state == "done", done.message
    [today] = runtime.store.days()
    assert today.fields[CLOCK_FIELD] == 0
    [baseline] = runtime.store.records(today.id).all(Plan)
    assert (baseline.name, baseline.engine, baseline.status, baseline.origin) == (
        "Базовый", "engine-baseline@1.0.0", "draft", "baseline"
    )
    assert runtime.store.cached(baseline.id, baseline.version).violations == ()


def test_the_baseline_is_not_duplicated_after_reopening_the_store(runtime, tmp_path):
    runner = commands.operations(runtime)
    done = finished(runner, runner.start_import("data-beeline.scenario-json", {"demo": b""}, DISPATCHER, None).id)
    assert done.state == "done", done.message
    [today] = runtime.store.days()
    [before] = runtime.store.records(today.id).all(Plan)
    runtime.store.close()
    reopened = open_store(tmp_path / "store", runtime.registry(PLUGINS).record_types())
    after = replace(runtime, store=reopened)
    try:
        assert day.ensure_baseline(after, today.id) == before
        assert day.ensure_baseline(after, today.id) == before
        assert reopened.records(today.id).all(Plan) == (before,)
    finally:
        reopened.close()


def test_restarting_a_day_creates_one_unselected_baseline(runtime):
    before, after = restarted(runtime, "demo")

    [baseline] = runtime.store.records(after).all(Plan)
    assert baseline.status == "draft"
    assert baseline.name == "Базовый"
    assert baseline.engine == "engine-baseline@1.0.0"
    assert baseline.routes == runtime.store.records(before).all(Plan)[0].routes


def call(runtime, name, args, day_id):
    command = CommandCall(name=f"data-beeline.{name}", args=args, day_id=day_id, request_id=f"{name}-{day_id}")
    return commands.execute(runtime, command, DISPATCHER)


def restarted(runtime, name):
    """Id дня, импортированного из встроенного дня name, и id его нового запуска."""
    runner = commands.operations(runtime)
    finished(runner, runner.start_import("data-beeline.scenario-json", {name: b""}, DISPATCHER, None).id)
    [today] = runtime.store.days()
    return today.id, day.restart(runtime, DISPATCHER, today.id).id


def test_a_restarted_run_keeps_the_area_of_the_imported_day(runtime):
    before, after = restarted(runtime, "yugo-vostok")

    answers = [call(runtime, "resize-crew", {"count": 3}, day_id) for day_id in (before, after)]

    assert answers == [Rejected(reasons=(message("data-beeline", "crew.too-small", min=9, cars=5),))] * 2


def test_a_restarted_run_keeps_the_presets_of_the_imported_day(runtime):
    _, run = restarted(runtime, "stage2-demo")

    assert isinstance(call(runtime, "fire-preset", {"index": 0}, run), Committed)


def test_an_export_imported_through_the_kernel_writes_only_declared_fields(runtime):
    runner = commands.operations(runtime)

    done = finished(
        runner, runner.start_import("data-beeline.beeline-csv", export_files("vostok"), DISPATCHER, None).id
    )
    [today] = runtime.store.days()

    assert done.state == "done", done.message
    assert len(runtime.store.records(today.id).all(Order)) == 66
    assert len(runtime.store.records(today.id).all(Engineer)) == 12
