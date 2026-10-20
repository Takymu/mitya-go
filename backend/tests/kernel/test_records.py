import pytest
from pydantic import ValidationError

from planner.kernel.records import (
    DEPARTED,
    ENGINEER_DELAYED,
    EVENT_DATA,
    ORDER_POSTPONED,
    Event,
    Plan,
    Point,
    PositionFact,
    StatusFact,
)
from planner.kernel.settings import KernelSettings, VariantParams


def test_second_attempt_of_a_visit_keeps_its_own_status_fact():
    first = StatusFact(engineer_id="e1", order_id="o1", status=DEPARTED, at_s=36_000)
    second = StatusFact(engineer_id="e1", order_id="o1", status=DEPARTED, at_s=43_200)

    assert first.id != second.id


def test_status_fact_id_is_stable_for_a_repeated_fact():
    fact = StatusFact(engineer_id="e1", order_id="o1", status=DEPARTED, at_s=36_000, source="field-sim")
    repeat = StatusFact(engineer_id="e1", order_id="o1", status=DEPARTED, at_s=36_000)

    assert fact.id == repeat.id == "e1:o1:departed:36000"


@pytest.mark.parametrize(
    "build",
    [
        lambda: StatusFact(engineer_id="e1:o1", order_id="o2", status=DEPARTED, at_s=0),
        lambda: StatusFact(engineer_id="e1", order_id="o1:o2", status=DEPARTED, at_s=0),
        lambda: PositionFact(engineer_id="e1:car", at_s=0, point=Point(lat=55.7, lon=37.6)),
    ],
)
def test_fact_with_a_colon_in_an_id_part_is_rejected(build):
    with pytest.raises(ValueError):
        build()


@pytest.mark.parametrize(
    ("kind", "data"),
    [
        (ENGINEER_DELAYED, {"engineer_id": "e1", "minutes": "1e9"}),
        (ENGINEER_DELAYED, {"engineer_id": "e1", "minutes": -600}),
        (ENGINEER_DELAYED, {"minutes": 30}),
        (ORDER_POSTPONED, {"order_id": "o1", "until": 2000}),
    ],
)
def test_base_event_data_outside_its_schema_is_rejected(kind, data):
    with pytest.raises(ValidationError):
        EVENT_DATA[kind].model_validate(data)


def test_base_event_data_inside_its_schema_is_read():
    assert EVENT_DATA[ENGINEER_DELAYED].model_validate({"engineer_id": "e1", "minutes": 30}).minutes == 30


@pytest.mark.parametrize("at", [-1, 1440])
def test_event_outside_the_day_is_rejected(at):
    with pytest.raises(ValueError):
        Event(id="ev1", at=at, kind=ENGINEER_DELAYED)


def test_plan_records_the_deployer_tier_order_and_the_engine():
    plan = Plan(
        id="p1", day_id="d1", version=1, routes={}, params=VariantParams(),
        tiers=("emergency", "main"), engine="engine-ortools 1.0.0",
    )

    assert (plan.tiers, plan.engine) == (("emergency", "main"), "engine-ortools 1.0.0")
    assert Plan(id="p2", day_id="d1", version=1, routes={}, params=VariantParams()).tiers == KernelSettings().tiers
