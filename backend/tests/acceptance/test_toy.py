import json
from pathlib import Path

import pytest
from planner.kernel.changes import Put
from planner.kernel.records import Day, Engineer, Order
from planner.plugins.data_beeline.records import DayPresets
from planner.plugins.data_beeline.systems import import_scenario_json

from tests.acceptance.toy import DAYS, FACTORS, REVIEWS
from tests.kernel.fakes import FakeView, empty_day

DATA = Path(__file__).parents[3] / "data"
VIEW = FakeView(records=(Day(id="d1", date="2026-08-18"),), day=empty_day("d1"))
COUNTS = {
    "toy-tier-conflict": (3, 1, 1),
    "toy-rec": (5, 1, 0),
    "toy-rate-tier-a": (2, 2, 0),
    "toy-rate-tier-b": (2, 2, 0),
    "toy-rate-tier-c": (2, 2, 0),
    "toy-rate-transition": (3, 5, 0),
    "toy-neighbor-far": (3, 2, 0),
    "toy-accident": (2, 2, 2),
    "toy-capacity": (30, 3, 0),
    "toy-duration-boundary": (2, 1, 0),
    "toy-old-json": (3, 1, 0),
    "toy-factors": (9, 1, 0),
    "toy-home": (4, 2, 0),
    "toy-house": (2, 1, 0),
    "toy-executor": (0, 4, 1),
    "toy-duration-day": (4, 2, 0),
    "toy-past": (14, 3, 1),
    "toy-two-emergencies": (2, 2, 2),
}


def records(changes, kind):
    return [
        change.record
        for change in changes
        if isinstance(change, Put) and isinstance(change.record, kind)
    ]


def test_every_toy_day_imports_through_data_beeline():
    assert set(DAYS) == set(COUNTS)
    for name, content in DAYS.items():
        changes = import_scenario_json(DATA, {f"{name}.json": content}, VIEW)
        orders, engineers = records(changes, Order), records(changes, Engineer)
        [presets] = records(changes, DayPresets)

        assert (len(orders), len(engineers), len(presets.presets)) == COUNTS[name], name
        assert {engineer.fields["workforce_id"] for engineer in engineers} == {"toy"}, (
            name
        )
        assert not [
            record.id for record in (*orders, *engineers) if ":" in record.id
        ], name


@pytest.mark.parametrize("name", REVIEWS)
def test_every_reviewed_engineer_exists_in_its_day(name):
    ids = {engineer["id"] for engineer in json.loads(DAYS[name])["engineers"]}
    assert set(REVIEWS[name]) <= ids


def test_every_factor_row_names_an_order_of_its_day():
    for name, rows in FACTORS.items():
        ids = {item["id"] for item in json.loads(DAYS[name])["orders"]}
        assert set(rows) <= ids


def test_capacity_orders_are_numbered_as_in_the_appendix():
    ids = [item["id"] for item in json.loads(DAYS["toy-capacity"])["orders"]]

    assert ids == [f"CP-O{number:02d}" for number in range(1, 31)]
