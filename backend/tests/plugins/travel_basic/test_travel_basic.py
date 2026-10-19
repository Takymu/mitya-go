import threading

import pytest
from planner.core.models import Transport
from planner.core.travel import TravelModel
from planner.kernel.messages import message
from planner.kernel.records import Point
from planner.kernel.runtime import commands, day

from tests.plugins.travel_roads.kernel import DAY, DISPATCHER, demo_points, make_runtime, view_of


def rows(matrix):
    return tuple(tuple(int(value) for value in row) for row in matrix)


@pytest.mark.parametrize("mode", [Transport.FOOT, Transport.BIKE, Transport.PUBLIC])
def test_the_demo_matrix_on_foot_by_bike_and_by_public_transport_equals_the_first_stage_estimate(tmp_path, monkeypatch, mode):
    places = demo_points()
    expected = TravelModel(places)

    matrix = view_of(make_runtime(tmp_path, monkeypatch)).travel(mode.value, [Point(*place) for place in places])

    assert matrix.time_min == rows(expected.time_min(mode))
    assert matrix.distance_m == rows(expected.distance_m())


def test_the_reference_describes_walking_cycling_and_public_transport_speeds(tmp_path, monkeypatch):
    text = commands.ask(make_runtime(tmp_path, monkeypatch), "travel-basic.describe", {}, DISPATCHER)

    assert [line.split(", ")[0] for line in text.splitlines()] == [
        "Пешком: надбавка 0 мин",
        "На велосипеде: надбавка 2 мин",
        "На общественном транспорте: надбавка 12 мин",
    ]
    assert text.splitlines()[2].endswith(
        "0-3: 14, 3-15: 20, 15+: 45; расстояние по прямой с коэффициентом извилистости"
    )


def test_each_calculation_notes_the_estimate_once_even_when_it_shares_the_cancel_flag(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch)
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=day.params_for(runtime, ()))
    cancel = threading.Event()

    first, second = (day.compute(runtime, request, cancel).plan.notes for _ in range(2))

    estimates = [message("travel-basic", "estimate", mode="bike"), message("travel-basic", "estimate", mode="foot")]
    assert sorted(first, key=str) == sorted(second, key=str) == estimates


def test_the_estimate_note_reads_as_an_estimate_by_speed(tmp_path, monkeypatch):
    view = view_of(make_runtime(tmp_path, monkeypatch))

    text = view.text(message("travel-basic", "estimate", mode="bike"))

    assert text.startswith("Время на велосипеде оценено по средней скорости")
