import sys
from datetime import date, timedelta
from functools import cache

import pytest
from planner.kernel.changes import Actor, CommandCall, Committed, Put
from planner.kernel.records import Day, Engineer, StatusFact
from planner.kernel.runtime import commands, loader
from planner.kernel.runtime.read import answer
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime
from planner.kernel.settings import Layer
from planner.plugins.execution_facts import Feedback

from tests.kernel.runtime.test_end_to_end import TOYS
from tests.plugins.data_beeline.test_kernel import CLOCK, DISPATCHER, ROADS, finished
from tests.plugins.data_beeline.test_scenario import DATA

PLUGINS = ("data-beeline", "execution-facts", "toy-start", "toy-roads", "toy-duration", "toy-coverage", "toy-engine")
ORDER = "V-001"


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    for plugin in (*TOYS, ROADS):
        monkeypatch.setitem(sys.modules, plugin.__name__, plugin)
    deployer = Layer(name="deployer", plugins=PLUGINS)
    registry = cache(lambda plugins: loader.load(plugins, deployer, DATA, tmp_path / "cache"))
    store = open_store(tmp_path / "store", registry(PLUGINS).record_types())
    return Runtime(store=store, registry=registry, deployer=deployer, clock=lambda: CLOCK)


def imported(runtime, name):
    """Id нового дня, импортированного из встроенного дня name."""
    known = {item.id for item in runtime.store.days()}
    runner = commands.operations(runtime)
    done = finished(runner, runner.start_import("data-beeline.scenario-json", {name: b""}, DISPATCHER, None).id)
    assert done.state == "done", done.message
    [today] = [item for item in runtime.store.days() if item.id not in known]
    return today.id


def reviews(runtime, day_id):
    return commands.ask(runtime, "execution-facts.of", {"day_id": day_id, "engineer_id": "E01"}, DISPATCHER)


def test_the_same_short_code_in_two_directories_keeps_reviews_apart(runtime):
    vostok, yugocentr = imported(runtime, "vostok"), imported(runtime, "yugocentr")
    before, before_vostok = reviews(runtime, yugocentr), reviews(runtime, vostok)
    done = StatusFact("E01", ORDER, "finished", 600 * 60, "test")
    runtime.store.apply(vostok, DISPATCHER, "kernel.facts", [Put(done)], CLOCK)

    call = CommandCall(
        name="execution-facts.feedback",
        args={"order_id": ORDER, "stars": 5},
        day_id=vostok,
        at=600,
        request_id="r1",
    )
    committed = commands.execute(runtime, call, Actor(kind="session", id="s1"))

    assert isinstance(committed, Committed)
    assert reviews(runtime, yugocentr) == before
    after = reviews(runtime, vostok)
    assert after[:-1] == before_vostok and after[-1]["stars"] == 5
    [given] = runtime.store.records(vostok).all(Feedback)
    assert given.person.startswith("vostok:") and given.engineer_id == "E01"
    assert {e.id for e in runtime.store.records(yugocentr).all(Engineer)} >= {"E01"}
    assert runtime.store.records(yugocentr).get(Engineer, "E01").fields["workforce_id"] == "yugocentr"


def test_the_plan_view_shows_the_short_engineer_code_in_both_directories(runtime):
    days = imported(runtime, "vostok"), imported(runtime, "yugocentr")

    for day_id in days:
        ids = [engineer.id for engineer in answer(runtime, DISPATCHER, "kernel.plan", {"day_id": day_id}).engineers]
        assert "E01" in ids and not any(":" in engineer_id for engineer_id in ids)


def test_the_demo_day_shares_the_directory_of_vostok(runtime):
    demo = imported(runtime, "demo")

    assert runtime.store.records(demo).get(Engineer, "E01").fields["workforce_id"] == "vostok"


def test_every_history_review_names_a_past_order_of_the_region(runtime):
    day_id = imported(runtime, "vostok")

    history = reviews(runtime, day_id)
    past = [review["past"] for review in history]

    assert len(history) >= 40 and all(past)
    assert reviews(runtime, day_id) == history
    assert len({order["id"] for order in past}) == len(past)
    assert all(order["id"].startswith("И-2026-") and order["work_type"] and order["address"] for order in past)
    assert all(order["actual_min"] > 0 and order["planned_min"] > 0 for order in past)
    assert all(order["finish"] > order["arrive"] for order in past)
    dates = [order["date"] for order in past]
    assert dates == sorted(dates)
    today = date.fromisoformat(runtime.store.records(day_id).get(Day, day_id).date)
    assert str(today - timedelta(days=90)) <= dates[0] and dates[-1] < str(today)
