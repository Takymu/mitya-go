import json

import pytest

from planner.kernel.changes import Block
from planner.kernel.messages import message
from planner.kernel.records import Order
from planner.plugins.data_beeline import systems

from tests.plugins.data_beeline.test_beeline import HEADER, OFFICE_ROW, export
from tests.plugins.data_beeline.test_scenario import DATA, VIEW, puts


def scenario_counts(orders, engineers=0, presets=0):
    scenario = json.loads((DATA / "scenarios" / "stage2-demo.json").read_text(encoding="utf-8"))
    order, engineer, event = scenario["orders"][0], scenario["engineers"][0], scenario["events"][0]
    scenario["orders"] = [{**order, "id": f"O-{index}"} for index in range(orders)]
    scenario["engineers"] = [{**engineer, "id": f"E-{index}"} for index in range(engineers)]
    scenario["events"] = [{**event, "order": {**order, "id": f"P-{index}"}} for index in range(presets)]
    return {"day.json": json.dumps(scenario).encode()}


@pytest.mark.parametrize(
    ("orders", "engineers", "presets", "reason"),
    [
        (1001, 0, 0, message("data-beeline", "import.too-many-orders", max=1000)),
        (1000, 0, 1, message("data-beeline", "import.too-many-orders", max=1000)),
        (1, 201, 0, message("data-beeline", "crew.too-large", max=200)),
    ],
    ids=["orders", "orders-with-presets", "engineers"],
)
def test_oversized_scenario_is_refused_before_record_conversion(orders, engineers, presets, reason, monkeypatch):
    def converted(order):
        pytest.fail("oversized scenario reached record conversion")

    monkeypatch.setattr(systems, "order_record", converted)

    assert systems.import_scenario_json(DATA, scenario_counts(orders, engineers, presets), VIEW) == Block(reason)


def test_csv_order_limit_is_checked_before_geocoding(tmp_path, monkeypatch):
    rows = [
        f"{index};Ремонт;Повреждение;17.08.2026 10:00;17.08.2026 12:00;Кузьминки;адрес;Новая"
        for index in range(1, 1002)
    ]
    files = export(OFFICE_ROW, *rows, name="vostok.csv", header=HEADER)

    def geocoded(*args):
        pytest.fail("oversized CSV reached geocoding")

    monkeypatch.setattr(systems, "geocoded", geocoded)

    assert systems.import_beeline_csv(DATA, tmp_path, files, VIEW) == Block(
        message("data-beeline", "import.too-many-orders", max=1000)
    )


def test_scenario_at_both_limits_can_be_imported():
    changes = systems.import_scenario_json(DATA, scenario_counts(1000, 200), VIEW)

    assert len(puts(changes, Order)) == 1000
