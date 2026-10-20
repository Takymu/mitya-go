from dataclasses import replace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from planner.kernel.changes import Put
from planner.kernel.evaluation import Explanation, Metric, Recommendation, Violation
from planner.kernel.messages import message
from planner.kernel.records import Engineer, Order, Point
from planner.kernel.runtime import day, http, loader
from planner.kernel.runtime.commands import operations
from planner.kernel.settings import Layer
from planner.kernel.terms import Allowed, PairPrice
from planner.plugins.recommendations import MANIFEST, Agreed, Settings
from planner.plugins.recommendations.window import nearest

from tests.kernel.runtime.test_end_to_end import module
from tests.plugins.recommendations.day import (
    CLOCK,
    DAY,
    DISPATCHER,
    ENGINEERS,
    ORDERS,
    ROUTES,
    ask,
    collected,
    make_runtime,
    plan,
    run,
    view_at,
)

TODAY = message("recommendations", "today")
TOMORROW = message("recommendations", "tomorrow")
AGREED = message("recommendations", "agreed", start=600, end=720, official_start=480, official_end=500)


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    return make_runtime(tmp_path, monkeypatch)


def test_an_order_left_out_of_the_plan_gets_today_and_tomorrow_recommendations(runtime):
    assert collected(runtime, "recommendations") == [
        Recommendation("o4", TODAY, "recommendations.today", {"order_id": "o4"}),
        Recommendation("o4", TOMORROW, "recommendations.tomorrow", {"order_id": "o4"}),
    ]


def found(start, end, engineer, at):
    return message("recommendations", "today.found", start=start, end=end, engineer=engineer, at=at).model_dump()


def test_the_nearest_other_window_takes_the_cheapest_insertion_that_keeps_every_visit_in_its_window(runtime):
    answer = ask(runtime, "recommendations.nearest", {"order_id": "o4"})

    assert answer == {
        "available": True,
        "window": [600, 720],
        "engineer_id": "e2",
        "start": 600,
        "added_m": 1110,
        "message": found(600, 720, "Петров", 600),
    }


def test_later_in_the_day_only_windows_after_now_are_offered_and_done_visits_stay_first(runtime):
    answer = ask(runtime, "recommendations.nearest", {"order_id": "o4", "at": 780})

    assert (answer["window"], answer["engineer_id"], answer["start"]) == ([840, 960], "e2", 840)


@pytest.mark.parametrize(("priority", "window"), [("normal", [600, 720]), ("urgent", [720, 840])])
def test_an_emergency_is_not_moved_earlier_than_its_own_window(tmp_path, monkeypatch, priority, window):
    urgent = Order(
        id="o4", point=Point(55.79, 37.60), fields={"window_start": 630, "window_end": 640, "priority": priority}
    )
    runtime = make_runtime(tmp_path, monkeypatch, orders=(*ORDERS[:3], urgent))

    assert ask(runtime, "recommendations.nearest", {"order_id": "o4"})["window"] == window


def test_no_window_is_offered_when_no_insertion_keeps_the_customer_window(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, settings={"recommendations": {"windows": [[500, 520]]}})

    answer = ask(runtime, "recommendations.nearest", {"order_id": "o4"})

    assert answer == {"available": False, "message": message("recommendations", "today.none").model_dump()}


def test_the_agreed_window_is_written_to_the_order_and_the_order_joins_the_route(runtime):
    committed = run(runtime, "recommendations.today", {"order_id": "o4", "window": [600, 720], "agreed": True})
    records = runtime.store.records(DAY.id)

    assert committed.version == 2
    assert plan(runtime).routes == {"e1": ("o1", "o2"), "e2": ("o3", "o4")}
    assert records.get(Order, "o4").fields == {"window_start": 600, "window_end": 720}
    assert records.get(Agreed, "o4") == Agreed("o4", 600, 720, 480, 500)
    assert collected(runtime, "recommendations") == []


@pytest.mark.parametrize(
    ("args", "reason"),
    [
        ({"order_id": "o4", "window": [600, 720]}, message("recommendations", "agreement")),
        ({"order_id": "o4", "window": [700, 800], "agreed": True}, message("recommendations", "today.changed")),
        (
            {"order_id": "o1", "window": [600, 720], "agreed": True},
            message("recommendations", "not-displaced", order="o1"),
        ),
    ],
)
def test_today_is_refused_without_agreement_for_a_changed_window_or_a_planned_order(runtime, args, reason):
    refused = run(runtime, "recommendations.today", args)

    assert refused.reasons == (reason,)
    assert plan(runtime).version == 1


def test_a_second_agreement_keeps_the_official_window_of_the_order(runtime):
    run(runtime, "recommendations.today", {"order_id": "o4", "window": [600, 720], "agreed": True})
    displaced = replace(plan(runtime), routes=ROUTES, version=3)
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.replan", [Put(displaced)], CLOCK)

    run(runtime, "recommendations.today", {"order_id": "o4", "window": [840, 960], "agreed": True}, at=780)

    assert runtime.store.records(DAY.id).get(Agreed, "o4") == Agreed("o4", 840, 960, 480, 500)


def test_the_order_card_says_the_window_was_agreed_with_the_customer(runtime):
    run(runtime, "recommendations.today", {"order_id": "o4", "window": [600, 720], "agreed": True})

    assert collected(runtime, "explanations") == [
        Explanation(AGREED, order_id="o4", topic="recommendations"),
    ]
    assert view_at(runtime, 480).text(AGREED) == "Окно 10:00-12:00 согласовано с клиентом, официальное 08:00-08:20"


def test_tomorrow_takes_the_order_out_of_today_and_the_card_says_when(runtime):
    committed = run(runtime, "recommendations.tomorrow", {"order_id": "o4", "agreed": True})
    lines = collected(runtime, "explanations")

    assert committed.version == 2 and "o4" not in view_at(runtime, 480).day.pool
    assert collected(runtime, "recommendations") == []
    assert lines == [
        Explanation(message("recommendations", "postponed", date="2026-10-20"), order_id="o4", topic="recommendations")
    ]
    assert view_at(runtime, 480).text(lines[0].message) == "Передана на 2026-10-20 после согласования с клиентом"


@pytest.mark.parametrize(
    ("args", "reason"),
    [
        ({"order_id": "o4"}, message("recommendations", "agreement")),
        ({"order_id": "o1", "agreed": True}, message("recommendations", "not-displaced", order="o1")),
    ],
)
def test_tomorrow_is_refused_without_agreement_or_for_a_planned_order(runtime, args, reason):
    assert run(runtime, "recommendations.tomorrow", args).reasons == (reason,)


def draft(runtime, **fields):
    """Вариант p2 от выбранного плана p1 с полями fields."""
    variant = replace(plan(runtime), id="p2", parent_id="p1", status="draft", **fields)
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.commit", [Put(variant)], CLOCK)


@pytest.mark.parametrize(
    ("name", "args", "place"),
    [
        ("recommendations.tomorrow", {"order_id": "o1", "agreed": True}, {"with_plan": False}),
        ("recommendations.tomorrow", {"order_id": "o1", "agreed": True}, {"plan_id": "p2"}),
        ("recommendations.today", {"order_id": "o1", "window": [600, 720], "agreed": True}, {"plan_id": "p2"}),
    ],
)
def test_an_order_the_selected_plan_serves_is_not_moved_from_another_variant_or_without_a_plan(
    tmp_path, monkeypatch, name, args, place
):
    served = replace(ORDERS[0], fields={"window_start": 540, "window_end": 600})
    runtime = make_runtime(tmp_path, monkeypatch, orders=(served, *ORDERS[1:]))
    draft(runtime, routes={"e1": ("o2",), "e2": ("o3",)})

    refused = run(runtime, name, args, **place)

    assert refused.reasons == (message("recommendations", "not-displaced", order="o1"),)
    assert "o1" in view_at(runtime, 480).day.pool
    assert runtime.store.records(DAY.id).get(Order, "o1") == served


def test_the_card_says_the_order_was_moved_only_from_the_minute_it_was_moved(runtime):
    run(runtime, "recommendations.tomorrow", {"order_id": "o4", "agreed": True}, at=780)

    assert collected(runtime, "explanations", 600) == []
    assert [line.order_id for line in collected(runtime, "explanations", 780)] == ["o4"]


@pytest.mark.parametrize("windows", [[[2000, 2100]], [[600, 1500]], [[-5, 50]], [[700, 600]], [[600, 720]] * 25])
def test_customer_windows_lie_inside_the_day_in_order_and_are_few(windows):
    problems = loader.check_settings(MANIFEST, Settings, {"windows": windows})

    assert problems == (message("kernel", "plugin.settings", plugin="recommendations"),)


def test_only_the_deployer_chooses_the_customer_windows(runtime):
    layer = Layer(name="plan", settings={"recommendations": {"windows": [[840, 960]]}})
    draft(runtime, params=day.params_for(runtime, (layer,)))

    assert ask(runtime, "recommendations.nearest", {"order_id": "o4", "plan_id": "p2"})["window"] == [600, 720]


def test_no_window_is_offered_while_the_plan_already_breaks_a_customer_window(tmp_path, monkeypatch):
    late = replace(ORDERS[2], fields={"window_start": 400, "window_end": 410})
    runtime = make_runtime(tmp_path, monkeypatch, orders=(*ORDERS[:2], late, ORDERS[3]))
    reason = message("recommendations", "plan-violations")

    answer = ask(runtime, "recommendations.nearest", {"order_id": "o4"})
    refused = run(runtime, "recommendations.today", {"order_id": "o4", "window": [600, 720], "agreed": True})

    assert answer == {"available": False, "message": reason.model_dump()}
    assert refused.reasons == (reason,) and refused.violations == ()


def test_an_agreed_window_that_is_still_free_is_applied_after_the_clock_passed_its_start(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, clock="2026-10-19T10:30:00+03:00")
    answer = ask(runtime, "recommendations.nearest", {"order_id": "o4", "at": 480})

    committed = run(runtime, "recommendations.today", {"order_id": "o4", "window": [600, 720], "agreed": True}, at=480)

    assert answer["window"] == [600, 720]
    assert committed.version == 2 and plan(runtime).routes["e2"] == ("o3", "o4")


NOBODY = module(
    "toy-nobody",
    lambda api: api.add("constraints", lambda view, nodes: [Allowed("o4", frozenset())]),
    uses=("allowed",),
)


def test_the_card_says_when_no_engineer_can_take_the_order_at_all(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, toys=(NOBODY,))

    answer = ask(runtime, "recommendations.nearest", {"order_id": "o4"})

    assert answer == {"available": False, "message": message("recommendations", "no-engineer").model_dump()}


@pytest.mark.parametrize(("order_id", "key"), [("o1", "not-displaced"), ("o44", "unknown"), ("", "unknown")])
def test_the_card_says_why_a_planned_or_unknown_order_gets_no_window(runtime, order_id, key):
    answer = ask(runtime, "recommendations.nearest", {"order_id": order_id})

    assert answer["message"] == message("recommendations", key, order=order_id).model_dump()


def test_a_moved_order_gets_no_window_today(runtime):
    run(runtime, "recommendations.tomorrow", {"order_id": "o4", "agreed": True})

    answer = ask(runtime, "recommendations.nearest", {"order_id": "o4"})

    assert answer["message"] == message("recommendations", "not-displaced", order="o4").model_dump()


def test_a_working_engineer_takes_the_order_before_an_idle_one_who_is_closer(tmp_path, monkeypatch):
    idle = Engineer(id="e3", name="Сидоров", mode="car", fields={"workforce_id": "vostok"})
    near = replace(ORDERS[3], point=Point(55.75, 37.61))
    runtime = make_runtime(tmp_path, monkeypatch, orders=(*ORDERS[:3], near), engineers=(*ENGINEERS, idle))

    answer = ask(runtime, "recommendations.nearest", {"order_id": "o4"})

    assert (answer["window"], answer["engineer_id"]) == ([600, 720], "e2")


PRICEY = module(
    "toy-pricey",
    lambda api: api.add("objective", lambda view, nodes: [PairPrice("e2", "o4", "main", 100_000)]),
    uses=("pair-price",),
)


def test_the_plan_prices_come_before_the_added_distance(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, toys=(PRICEY,))

    answer = ask(runtime, "recommendations.nearest", {"order_id": "o4"})

    assert (answer["window"], answer["engineer_id"]) == ([600, 720], "e1")


def test_today_needs_a_plan_to_place_the_order_in(runtime):
    args = {"order_id": "o4", "window": [600, 720], "agreed": True}

    assert run(runtime, "recommendations.today", args, with_plan=False).reasons == (
        message("recommendations", "no-plan"),
    )


def test_the_answer_shows_the_added_metres_of_the_found_insertion(runtime):
    found = nearest("o4", Settings().windows, 480, view_at(runtime, 480))

    answer = ask(runtime, "recommendations.nearest", {"order_id": "o4"})

    assert answer["available"] is True
    assert (answer["window"], answer["engineer_id"], answer["start"]) == ([600, 720], "e2", 600)
    assert answer["added_m"] == found.added_m and isinstance(answer["added_m"], int) and answer["added_m"] > 0


def test_the_plugin_has_a_frontend_part_listed_on_the_plugins_page(runtime):
    app = FastAPI()
    app.include_router(http.router(runtime, operations(runtime)))

    statuses = TestClient(app).get("/api/plugins").json()

    assert MANIFEST.frontend is True
    assert [status["manifest"]["frontend"] for status in statuses if status["manifest"]["id"] == "recommendations"] == [
        True
    ]


def test_nearest_with_a_limit_offers_several_windows_each_with_a_checked_insertion_and_metric_changes(runtime):
    answer = ask(runtime, "recommendations.nearest", {"order_id": "o4", "limit": 3})
    options = answer["options"]

    assert (answer["window"], answer["engineer_id"]) == (options[0]["window"], options[0]["engineer_id"])
    assert len(options) >= 2 and len({tuple(option["window"]) for option in options}) == len(options)
    assert options[0]["window"] == [600, 720] and options[1]["window"] == [720, 840]
    for option in options:
        assert {"engineer_id", "start", "added_m", "metrics"} <= option.keys()
        assert option["window"][0] <= option["start"] <= option["window"][1]
        assert option["metrics"]["kernel.placed"] == 1
        assert option["metrics"]["kernel.distance"] == option["added_m"] > 0
        assert option["needs_agreement"] is True
    original, today, tomorrow = answer["alternatives"]
    assert original["kind"] == "original" and not original["available"]
    assert original["reason"]["key"] == "recommendations.original.none"
    assert original["needs_agreement"] is False
    assert today["kind"] == "today" and today["available"] and today["needs_agreement"]
    assert today["options"] == options
    assert tomorrow["kind"] == "tomorrow" and not tomorrow["available"]
    assert tomorrow["reason"]["key"] == "recommendations.today.available"


def test_original_window_is_offered_on_another_engineer_without_agreement(tmp_path, monkeypatch):
    waiting = replace(ORDERS[3], fields={"window_start": 600, "window_end": 720})
    runtime = make_runtime(tmp_path, monkeypatch, orders=(*ORDERS[:3], waiting))
    previous = replace(plan(runtime), id="p0", status="draft", routes={"e2": ("o4",)})
    current = replace(plan(runtime), parent_id=previous.id)
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.seed", [Put(previous), Put(current)], CLOCK)

    answer = ask(runtime, "recommendations.nearest", {"order_id": "o4", "limit": 3})
    original = answer["alternatives"][0]
    option = original["options"][0]

    assert original["available"] and not original["needs_agreement"]
    assert option["window"] == [600, 720] and option["engineer_id"] == "e1"
    assert not option["needs_agreement"] and option["metrics"]["kernel.placed"] == 1
    assert original["command"] == "manual-edit.move"
    routes = {**current.routes, "e1": ("o1", "o2", "o4")}
    assert original["args"] == {"order_id": "o4", "engineer_id": "e1", "position": 2}
    assert view_at(runtime, 480).evaluate(routes).violations == ()
    assert runtime.store.records(DAY.id).get(Order, "o4") == waiting


@pytest.mark.parametrize("nobody", [False, True])
def test_no_solution_today_offers_next_day_with_a_reason_and_without_a_slot(tmp_path, monkeypatch, nobody):
    runtime = make_runtime(
        tmp_path,
        monkeypatch,
        settings={"recommendations": {"windows": [[500, 520]]}},
        toys=(NOBODY,) if nobody else (),
    )

    answer = ask(runtime, "recommendations.nearest", {"order_id": "o4", "limit": 3})
    original, today, tomorrow = answer["alternatives"]

    assert not answer["available"] and answer["options"] == []
    assert not original["available"] and not today["available"]
    assert tomorrow["available"] and tomorrow["needs_agreement"]
    assert tomorrow["date"] == "2026-10-20"
    assert tomorrow["reason"]["key"] == f"recommendations.{'no-engineer' if nobody else 'today.none'}"
    assert tomorrow["command"] == "recommendations.tomorrow" and tomorrow["args"] == {"order_id": "o4"}
    assert not {"window", "start", "engineer_id"}.intersection(tomorrow)


def test_recommendations_check_the_complete_plan_before_offering_an_insertion(tmp_path, monkeypatch):
    def check(evaluation, view):
        placed = {visit.order_id for route in evaluation.routes.values() for visit in route.visits}
        return [Violation(message("toy-conflict", "conflict"))] if {"o1", "o4"} <= placed else []

    conflict = module("toy-conflict", lambda api: api.add("checks", check))
    runtime = make_runtime(tmp_path, monkeypatch, toys=(conflict,))

    answer = ask(runtime, "recommendations.nearest", {"order_id": "o4", "limit": 3})

    assert not answer["available"]
    assert answer["message"]["key"] == "recommendations.today.none"
    assert answer["options"] == []


def test_today_applies_any_offered_window_after_rechecking_it(tmp_path, monkeypatch):
    offered = ask(make_runtime(tmp_path, monkeypatch), "recommendations.nearest", {"order_id": "o4", "limit": 3})

    for index, option in enumerate(offered["options"]):
        (tmp_path / str(index)).mkdir()
        runtime = make_runtime(tmp_path / str(index), monkeypatch)
        args = {"order_id": "o4", "window": option["window"], "agreed": True}

        committed = run(runtime, "recommendations.today", args)

        assert committed.version == 2
        assert "o4" in plan(runtime).routes[option["engineer_id"]]
        order = runtime.store.records(DAY.id).get(Order, "o4")
        assert [order.fields["window_start"], order.fields["window_end"]] == option["window"]


def placed_or_not(evaluation, view):
    placed = any(visit.order_id == "o4" for route in evaluation.routes.values() for visit in route.visits)
    return [Metric(f"toy-sometimes.{'with' if placed else 'without'}-o4", 400, message("toy-sometimes", "metric"))]


SOMETIMES = module("toy-sometimes", lambda api: api.add("metrics", placed_or_not))


def test_a_metric_missing_on_one_side_of_the_insertion_has_no_change(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, toys=(SOMETIMES,))

    [option, *_] = ask(runtime, "recommendations.nearest", {"order_id": "o4", "limit": 3})["options"]

    assert option["metrics"]["toy-sometimes.with-o4"] is None
    assert option["metrics"]["toy-sometimes.without-o4"] is None
    assert option["metrics"]["kernel.placed"] == 1
