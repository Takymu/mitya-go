import pytest
from planner.kernel.evaluation import Evaluation
from planner.kernel.records import Engineer, Event, Order, Point, Route, StatusFact, Visit
from planner.plugins.kpi_industry import industry

from tests.kernel.fakes import FakeView, empty_day

PLACE = Point(55.75, 37.60)


def order(order_id, priority, start, end, **fields):
    return Order(order_id, PLACE, {"priority": priority, "window_start": start, "window_end": end, **fields})


RECORDS = (
    order("o1", "urgent", 540, 600),
    order("o3", "normal", 600, 660),
    order("o4", "urgent", 480, 1080),
    order("o2", "urgent", 780, 1080, reported_at=900),
    order("o8", "urgent", 540, 1080, reported_at=600),
    order("o5", "urgent", 480, 1080),
    order("o6", "normal", 480, 1080),
    order("o7", "urgent", 480, 1080),
    Engineer("e1", "Иванов", "car", fields={"shift_start": 480, "shift_end": 1080}),
    Engineer("e2", "Петров", "car", fields={"shift_start": 540, "shift_end": 1020}),
    Engineer("e3", "Сидоров", "car"),
    Event("ev1", 600, "order-added", {"order_id": "o4"}),
    Event("ev2", 700, "order-added", {"order_id": "o5"}),
)
EVALUATION = Evaluation(
    routes={
        "e1": Route(
            "e1",
            (
                Visit("o1", 530, 550, 560, 590, 20),
                Visit("o3", 590, 640, 650, 680, 50),
                Visit("o4", 680, 690, 690, 720, 10),
            ),
            travel_min=80,
            work_min=90,
            wait_min=20,
        ),
        "e2": Route(
            "e2",
            (Visit("o2", 880, 900, 1000, 1060, 20), Visit("o8", 1060, 1070, 1070, 1100, 10)),
            break_span=(930, 960),
            travel_min=30,
            work_min=90,
            wait_min=70,
        ),
        "e3": Route("e3"),
    },
    unassigned=("o5", "o6"),
)


def rows(evaluation=EVALUATION, settings=None, records=RECORDS, at=0):
    view = FakeView(records=records, settings=settings or {}, day=empty_day(at=at))
    return {metric.key: metric for metric in industry(evaluation, view)}


def test_service_rows_come_from_the_validator_times():
    found = {key: (metric.value, metric.better, metric.unit) for key, metric in rows().items()}

    assert found == {
        "kpi-industry.emergencies-in-norm": (2, "higher", "count"),
        "kpi-industry.visits-with-margin": (3, "higher", "count"),
        "kpi-industry.orders-per-engineer": (2.5, "higher", ""),
        "kpi-industry.load-least": (pytest.approx(0.25), None, "share"),
        "kpi-industry.load-most": (pytest.approx(17 / 60), None, "share"),
        "kpi-industry.load-spread": (pytest.approx(1 / 30), "lower", "share"),
        "kpi-industry.travel-share": (pytest.approx(11 / 38), "lower", "share"),
        "kpi-industry.wait-median": (10, "lower", "min"),
        "kpi-industry.wait-total": (90, "lower", "min"),
    }


def test_labels_carry_the_norms_but_no_totals_or_engineer_names_of_one_plan():
    found = {key.removeprefix("kpi-industry."): metric.label.params for key, metric in rows().items()}

    assert found["emergencies-in-norm"] == {"norm": 120}
    assert found["visits-with-margin"] == {"margin": 15}
    assert found["load-least"] == found["load-most"] == {}


def test_the_norm_and_the_margin_follow_the_settings():
    found = rows(settings={"emergency_norm_min": 600, "margin_min": 5})

    assert found["kpi-industry.emergencies-in-norm"].value == 3
    assert found["kpi-industry.visits-with-margin"].value == 5


def test_a_plan_without_visits_shows_only_the_emergencies_left_unplaced():
    empty = Evaluation(routes={"e1": Route("e1")}, unassigned=("o5", "o6"))

    found = rows(empty)

    assert [(metric.key, metric.value) for metric in found.values()] == [("kpi-industry.emergencies-in-norm", 0)]


def test_an_emergency_without_a_report_time_is_not_measured():
    unreported = Evaluation(routes={"e1": Route("e1", (Visit("o1", 530, 550, 560, 590, 20),))})

    assert "kpi-industry.emergencies-in-norm" not in rows(unreported)


SOS = order("sos", "urgent", 480, 1080, reported_at=847)


def counted(found):
    return found["kpi-industry.emergencies-in-norm"].value, found["kpi-industry.visits-with-margin"].value


def test_a_work_start_taken_from_the_departure_counts_neither_in_the_norm_nor_with_margin():
    on_the_way = Evaluation(routes={"e1": Route("e1", (Visit("sos", 860, 860, 860, 1020, frozen=True),))})
    departed = StatusFact("e1", "sos", "departed", 860 * 60)

    assert counted(rows(on_the_way, records=(SOS, *RECORDS, departed), at=870)) == (0, 0)


def test_a_started_fact_or_a_visit_without_facts_gives_the_work_start():
    other = order("sos2", "urgent", 480, 1080, reported_at=847)
    frozen = Evaluation(
        routes={
            "e1": Route("e1", (Visit("sos", 860, 890, 900, 1020, frozen=True),)),
            "e2": Route("e2", (Visit("sos2", 850, 860, 860, 900, frozen=True),)),
        }
    )
    facts = (StatusFact("e1", "sos", "departed", 860 * 60), StatusFact("e1", "sos", "started", 900 * 60))

    assert counted(rows(frozen, records=(SOS, other, *RECORDS, *facts), at=910)) == (2, 2)
