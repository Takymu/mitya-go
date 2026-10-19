import pytest
from planner.kernel.api import StartPoint
from planner.kernel.records import Engineer, Point

from tests.plugins.start_home.kernel import (
    ENGINEERS,
    SOLVING,
    compute,
    make_runtime,
    view_of,
)

KASHIRA = Point(54.83, 38.15, "База Кашира")
OFFICE = Point(55.70, 37.70, "Офис участка")


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    return make_runtime(tmp_path, monkeypatch)


def test_an_engineer_starts_from_his_field_base(runtime):
    view = view_of(runtime, ("start-office",))

    assert view.start_point(ENGINEERS[1]) == StartPoint(KASHIRA)


def test_the_office_mode_sends_everyone_to_the_day_office(runtime):
    view = view_of(runtime, ("start-office",), {"start-office": {"mode": "office"}})

    assert [view.start_point(engineer) for engineer in ENGINEERS] == [StartPoint(OFFICE), StartPoint(OFFICE)]


def test_a_listed_engineer_starts_from_the_office_and_the_rest_from_their_bases(runtime):
    view = view_of(runtime, ("start-office",), {"start-office": {"office_engineers": ["e2"]}})

    assert view.start_point(ENGINEERS[1]) == StartPoint(OFFICE)


def test_an_engineer_without_a_base_starts_from_the_office(runtime):
    view = view_of(runtime, ("start-office",))

    assert view.start_point(Engineer(id="e9", name="Сидоров", mode="car")) == StartPoint(OFFICE)


def test_the_route_card_names_the_base_or_the_office(runtime):
    settings = {"start-office": {"office_engineers": ["e2"]}}
    view = view_of(runtime, ("start-office",), settings)
    outcome = compute(runtime, ("start-office", *SOLVING), settings)

    lines = [line for line in view.explain(outcome.evaluation) if line.topic == "start"]

    assert {line.engineer_id: view.text(line.message) for line in lines} == {
        "e1": "Выезд из офиса Офис участка",
        "e2": "Выезд из офиса Офис участка",
    }


@pytest.mark.parametrize(
    "start",
    ["ул. Ленина 1", {"lat": "", "lon": 37}, {"lat": float("nan"), "lon": 37}, {"lat": 91, "lon": 37}],
    ids=["address-only", "empty-lat", "nan", "out-of-range"],
)
def test_a_base_without_usable_coordinates_sends_the_engineer_to_the_office(runtime, start):
    view = view_of(runtime, ("start-office",))

    assert view.start_point(Engineer(id="e9", name="Сидоров", mode="car", fields={"start": start})) == StartPoint(OFFICE)
