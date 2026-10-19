import pytest
from planner.ingest import engineers as legacy_engineers
from planner.ingest import store as legacy_store
from planner.kernel.changes import Block, Delete, Put
from planner.kernel.messages import message
from planner.kernel.records import Engineer, Event, Order
from planner.plugins.data_beeline.systems import fire_preset, import_scenario_json, resize_crew

from tests.kernel.fakes import FakeView
from tests.plugins.data_beeline.test_scenario import DATA, VIEW, legacy_engineer, puts, stage2_demo_with


def imported(name, content=b""):
    """Вид дня после импорта встроенного дня name или файла content."""
    changes = import_scenario_json(DATA, {name: content}, VIEW)
    return FakeView(records=tuple(change.record for change in changes), day=VIEW.day)


@pytest.mark.parametrize(("name", "region", "count"), [("demo", "vostok", 8), ("yugo-vostok", "yugo-vostok", 10)])
def test_a_new_crew_size_gives_the_crew_of_the_current_resize_and_drops_the_extra_engineers(name, region, count):
    changes = resize_crew(DATA, {"count": count}, imported(name))
    legacy = legacy_engineers.resize(legacy_store.load(name), count, region_id=region)

    assert {
        engineer.id: (engineer.name, engineer.mode, dict(engineer.fields))
        for engineer in puts(changes, Engineer).values()
    } == {engineer.id: legacy_engineer(engineer, legacy) for engineer in legacy.engineers}
    assert [change for change in changes if isinstance(change, Delete)] == [
        Delete(Engineer, f"E{number:02d}") for number in range(count + 1, 13)
    ]


def test_a_crew_below_the_area_minimum_is_refused():
    answer = resize_crew(DATA, {"count": 5}, imported("demo"))

    assert answer == Block(message("data-beeline", "crew.too-small", min=6, cars=2))


def test_a_crew_above_the_largest_size_is_refused():
    answer = resize_crew(DATA, {"count": 101}, imported("demo"))

    assert answer == Block(message("data-beeline", "crew.too-large", max=100))


def test_a_preset_adds_its_order_and_the_kernel_event_at_its_minute():
    changes = fire_preset({"index": 0}, imported("demo"))

    assert changes[1] == Put(
        Event(id="data-beeline.preset-0", at=750, kind="order-added", data={"order_id": "SOS-067"})
    )
    assert isinstance(changes[0].record, Order) and changes[0].record.id == "SOS-067"


def test_a_cancel_preset_has_no_order():
    changes = fire_preset({"index": 1}, imported("demo"))

    assert changes == [
        Put(Event(id="data-beeline.preset-1", at=670, kind="order-cancelled", data={"order_id": "V-011"}))
    ]


def test_an_unknown_preset_is_refused():
    assert fire_preset({"index": 3}, imported("demo")) == Block(message("data-beeline", "preset.unknown", index="3"))


def test_a_preset_whose_order_is_already_in_the_day_is_refused():
    view = imported("demo")
    fired = FakeView(records=(*view.records, *(change.record for change in fire_preset({"index": 0}, view))))

    assert fire_preset({"index": 0}, fired) == Block(message("data-beeline", "preset.order-exists", order="SOS-067"))


def test_a_preset_after_its_order_window_closed_is_refused():
    view = imported("day.json", stage2_demo_with(("events", 0, "time"), "11:30"))

    assert fire_preset({"index": 0}, view) == Block(message("data-beeline", "preset.window-closed", order="S-U1"))
