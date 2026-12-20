import pytest
from planner.kernel.changes import Block
from planner.kernel.records import Engineer, Order, Point
from planner.kernel.vocabulary import BreakRule

from tests.plugins.time_windows.kernel import make_runtime, params, view_of

ENGINEERS = (
    Engineer(id="e1", name="Иванов", mode="car", fields={"shift_start": 600, "shift_end": 1080}),
    Engineer(id="e2", name="Петров", mode="car", fields={"shift_start": 840, "shift_end": 1320}),
    Engineer(id="e3", name="Сидоров", mode="car", fields={"shift_start": 900, "shift_end": 1200}),
)
MORNING = Order(id="o1", point=Point(55.76, 37.60), fields={"window_start": 600, "window_end": 720})
NOON = Order(id="o2", point=Point(55.77, 37.60), fields={"window_start": 780, "window_end": 790, "duration_min": 120})


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    return make_runtime(tmp_path, monkeypatch, ENGINEERS, (MORNING, NOON))


def rules(view):
    return {spec.id: spec.break_rule for spec in view.instance().routes}


def test_lunch_starts_between_one_and_two_fifteen_or_around_the_middle_of_a_long_shift(runtime):
    assert rules(view_of(runtime)) == {
        "e1": BreakRule(earliest=780, latest=855, minutes=45),
        "e2": BreakRule(earliest=1020, latest=1095, minutes=45),
        "e3": None,
    }


def test_an_engineer_free_only_after_the_last_lunch_start_gets_no_lunch(runtime):
    assert rules(view_of(runtime, at_s=52_000))["e1"] is None


def lines(view, routes):
    return [
        (line.engineer_id, view.text(line.message))
        for line in view.explain(view.evaluate(routes))
        if line.topic == "break"
    ]


def test_the_route_card_shows_the_planned_lunch(runtime):
    assert lines(view_of(runtime), {"e1": ["o1"]}) == [("e1", "Обед 13:00-13:45")]


def test_a_route_without_room_for_lunch_says_so(runtime):
    assert lines(view_of(runtime), {"e1": ["o2"]}) == [("e1", "Не удалось поставить обед с 13:00 до 15:00")]


@pytest.mark.parametrize("lunch", [{"window_from": 900, "window_until": 780}, {"window_from": 870, "window_until": 900}])
def test_a_lunch_window_that_cannot_hold_the_lunch_is_refused(runtime, lunch):
    assert isinstance(params(runtime, {"lunch-break": lunch}), Block)
    assert not isinstance(params(runtime, {"lunch-break": {"window_from": 870, "window_until": 915}}), Block)


@pytest.mark.parametrize("half_window", [0, 22])
def test_a_fallback_window_shorter_than_lunch_is_refused(runtime, half_window):
    assert isinstance(params(runtime, {"lunch-break": {"half_window": half_window}}), Block)
    assert rules(view_of(runtime, {"lunch-break": {"half_window": 23}}))["e2"] == BreakRule(
        earliest=1057, latest=1058, minutes=45
    )


def test_an_order_left_out_only_because_it_takes_the_lunch_says_so(runtime):
    view = view_of(runtime)

    found = view.explain(view.evaluate({}))

    assert [(line.order_id, view.text(line.message)) for line in found if line.order_id == "o2"] == [
        ("o2", "Заявка помещается в окно клиента, но тогда не помещается обед")
    ]
