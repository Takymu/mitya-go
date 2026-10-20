from dataclasses import replace
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from planner.core import models
from planner.core.home import synthetic_home
from planner.kernel.api import StartPoint
from planner.kernel.changes import Put
from planner.kernel.messages import message
from planner.kernel.records import Day, Engineer, Order, Point, PositionFact
from planner.kernel.runtime import commands, http
from planner.plugins.start_home import MANIFEST, Settings, chosen

from tests.plugins.start_home.kernel import (
    ALL,
    CLOCK,
    DISPATCHER,
    ENGINEERS,
    ORDERS,
    SOLVING,
    compute,
    imported,
    make_runtime,
    view_of,
)

HOME = Point(55.80, 37.50, "Дом Иванова")
OFFICE = Point(55.70, 37.70, "Офис участка")
KASHIRA = Point(54.83, 38.15, "База Кашира")


SIDOROV = Engineer(id="e3", name="Сидоров", mode="car", fields={"workforce_id": "w3"})


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    return make_runtime(tmp_path, monkeypatch, (*ENGINEERS, SIDOROV))


def first_stage_home(engineer):
    """Синтетический дом первого этапа для того же инженера на тех же заявках."""
    place = engineer.fields.get("start")
    start = models.Point(**place) if place else models.Point(address="")
    office = models.Point(address="Офис участка", lat=55.70, lon=37.70)
    orders = [models.Point(address=order.id, lat=order.point.lat, lon=order.point.lon) for order in ORDERS]
    stage1 = SimpleNamespace(
        id=engineer.id,
        name=engineer.name,
        workforce_id=engineer.fields.get("workforce_id", ""),
        start=start,
        default_start=start,
    )
    home = synthetic_home(SimpleNamespace(office=office, orders=orders), stage1)
    return home.lat, home.lon


def test_a_chosen_engineer_starts_from_the_home_in_his_data(runtime):
    view = view_of(runtime, ("start-home",), {"start-home": {"engineers": ["e1"]}})

    assert view.start_point(ENGINEERS[0]) == StartPoint(HOME)


def test_the_first_plugin_in_the_config_that_answers_gives_the_start(runtime):
    home_first = view_of(runtime, ("start-home", "start-office"), {"start-home": {"engineers": ["e1"]}})
    office_first = view_of(runtime, ("start-office", "start-home"), {"start-home": {"engineers": ["e1"]}})

    assert [home_first.start_point(engineer).point for engineer in ENGINEERS] == [HOME, KASHIRA]
    assert [office_first.start_point(engineer).point for engineer in ENGINEERS] == [OFFICE, KASHIRA]


def test_an_engineer_nobody_answers_for_is_not_planned(runtime):
    outcome = compute(runtime, ("start-home", *SOLVING), {"start-home": {"engineers": ["e1"]}})

    assert set(outcome.plan.routes) == {"e1"}
    assert message("kernel", "start.missing", engineer="e2") in outcome.plan.notes


def test_an_engineer_from_home_leaves_no_earlier_than_the_ready_minute(runtime):
    outcome = compute(runtime, ALL, {"start-home": {"engineers": ["e1"], "ready_at": 600}})

    assert outcome.evaluation.routes["e1"].visits[0].depart == 600


@pytest.mark.parametrize("engineer", [ENGINEERS[1], SIDOROV], ids=["far-base", "office-near-orders"])
def test_an_engineer_without_a_home_gets_the_first_stage_synthetic_home(runtime, engineer):
    view = view_of(runtime, ("start-home",), {"start-home": {"everyone": True}})

    place = view.start_point(engineer).point

    assert (place.lat, place.lon) == pytest.approx(first_stage_home(engineer))


def start_lines(view, evaluation):
    """Строки объяснений о старте по инженерам в тексте на языке вида."""
    lines = (line for line in view.explain(evaluation) if line.topic == "start")
    return {line.engineer_id: view.text(line.message) for line in lines}


def test_the_route_card_tells_where_each_engineer_leaves_from(runtime):
    settings = {"start-home": {"engineers": ["e1", "e3"]}}
    outcome = compute(runtime, ALL, settings)
    view = view_of(runtime, ALL, settings)

    assert start_lines(view, outcome.evaluation) == {
        "e1": "Выезд из дома",
        "e2": "Выезд с базы База Кашира",
        "e3": "Выезд из дома (условная точка)",
    }
    assert start_lines(replace(view, lang="en"), outcome.evaluation)["e3"] == "Leaves from home (estimated point)"


def test_a_chosen_engineer_without_any_start_is_left_to_the_missing_start_note(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, (ENGINEERS[1], SIDOROV), Day(id="d1", date="2026-10-19"))
    settings = {"start-home": {"engineers": ["e3"]}}
    outcome = compute(runtime, ALL, settings)

    assert set(outcome.plan.routes) == {"e2"}
    assert message("kernel", "start.missing", engineer="e3") in outcome.plan.notes
    assert start_lines(view_of(runtime, ALL, settings), outcome.evaluation) == {"e2": "Выезд с базы База Кашира"}


def test_a_chosen_engineer_without_a_home_is_told_the_usual_start_applies(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, (SIDOROV,), Day(id="d1", date="2026-10-19"))
    plugins = ("start-home", "toy-start", *SOLVING)
    settings = {"start-home": {"engineers": ["e3"]}}
    outcome = compute(runtime, plugins, settings)

    assert set(outcome.plan.routes) == {"e3"}
    assert start_lines(view_of(runtime, plugins, settings), outcome.evaluation) == {
        "e3": "Домашняя точка не задана, выезд по обычному правилу",
    }


def test_an_engineer_who_has_left_is_no_longer_explained_as_starting_from_home(runtime):
    settings = {"start-home": {"engineers": ["e1", "e3"]}}
    outcome = compute(runtime, ALL, settings)
    moved = PositionFact(engineer_id="e1", at_s=9 * 3600, point=Point(55.75, 37.60))
    runtime.store.apply("d1", DISPATCHER, "kernel.fact", [Put(moved)], CLOCK)

    later = view_of(runtime, ALL, settings, at_s=10 * 3600)

    assert later.start_point(ENGINEERS[0]).point == HOME
    assert set(start_lines(later, outcome.evaluation)) == {"e2", "e3"}


def test_a_synthetic_home_stays_put_when_an_order_is_added_after_import(runtime):
    settings = {"start-home": {"engineers": ["e3"]}}
    assert imported(runtime).state == "done"
    before = view_of(runtime, ALL, settings).start_point(SIDOROV)
    added = Order(id="o9", point=Point(55.75, 37.80))
    runtime.store.apply("d1", DISPATCHER, "kernel.event", [Put(added)], CLOCK)

    assert view_of(runtime, ALL, settings).start_point(SIDOROV) == before


@pytest.mark.parametrize(
    "place",
    ["ул. Ленина 1", {"lat": "", "lon": 37}, {"lat": float("nan"), "lon": 37}, {"lat": 55, "lon": 181}],
    ids=["address-only", "empty-lat", "nan", "out-of-range"],
)
def test_a_home_or_base_without_usable_coordinates_is_ignored(runtime, place):
    view = view_of(runtime, ("start-home",), {"start-home": {"everyone": True}})
    broken = replace(SIDOROV, fields={**SIDOROV.fields, "home": place, "start": place})

    assert view.start_point(broken) == view.start_point(SIDOROV)


def test_home_start_needs_home_in_allowed_modes(tmp_path, monkeypatch):
    office_only = replace(ENGINEERS[0], fields={**ENGINEERS[0].fields, "start_modes": ["office"]})
    runtime = make_runtime(tmp_path, monkeypatch, (office_only, ENGINEERS[1], SIDOROV))
    settings = {"start-home": {"engineers": ["e1", "e3"]}}
    outcome = compute(runtime, ALL, settings)
    view = view_of(runtime, ALL, settings)
    lines = [(line.engineer_id, line.message) for line in view.explain(outcome.evaluation) if line.topic == "start"]

    assert view.start_point(office_only).point == OFFICE
    assert ("e1", message("start-home", "not-allowed")) in lines
    assert view.text(message("start-home", "not-allowed")) == "Выезд из дома не разрешён, выезд по обычному правилу"
    assert start_lines(view, outcome.evaluation)["e3"] == "Выезд из дома (условная точка)"


def test_an_engineer_not_allowed_home_without_another_start_is_left_to_the_missing_start_note(tmp_path, monkeypatch):
    office_only = replace(ENGINEERS[0], fields={**ENGINEERS[0].fields, "start_modes": ["office"]})
    runtime = make_runtime(tmp_path, monkeypatch, (office_only, SIDOROV))
    plugins = ("start-home", *SOLVING)
    settings = {"start-home": {"engineers": ["e1", "e3"]}}
    outcome = compute(runtime, plugins, settings)

    assert set(outcome.plan.routes) == {"e3"}
    assert message("kernel", "start.missing", engineer="e1") in outcome.plan.notes
    assert start_lines(view_of(runtime, plugins, settings), outcome.evaluation) == {
        "e3": "Выезд из дома (условная точка)",
    }


def test_the_plugin_has_an_engineer_card_module(runtime):
    app = FastAPI()
    app.include_router(http.router(runtime, commands.operations(runtime)))

    statuses = TestClient(app, headers={"X-Session": "s1"}).get("/api/plugins").json()

    assert MANIFEST.frontend is True
    assert [status["manifest"]["frontend"] for status in statuses if status["manifest"]["id"] == "start-home"] == [True]


def test_a_share_picks_a_stable_part_of_the_engineers():
    team = [Engineer(id=f"e{number}", name=f"Инженер {number}", mode="car") for number in range(20)]

    def picked(share):
        settings = Settings(share=share)
        return {engineer.id for engineer in team if chosen(engineer, settings)}

    half = picked(0.5)
    assert 0 < len(half) < len(team)
    assert picked(0.5) == half
    assert picked(0.0) == set()
    assert picked(1.0) == {engineer.id for engineer in team}
