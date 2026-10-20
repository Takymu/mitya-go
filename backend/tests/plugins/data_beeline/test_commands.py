from dataclasses import replace

import pytest
from planner.ingest import engineers as legacy_engineers
from planner.ingest import store as legacy_store
from planner.kernel.changes import Block, Delete, Put
from planner.kernel.messages import message
from planner.kernel.records import Day, Engineer, Event, Order
from planner.plugins.data_beeline.systems import add_order, fire_preset, import_scenario_json, resize_crew, update_day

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
    answer = resize_crew(DATA, {"count": 201}, imported("demo"))

    assert answer == Block(message("data-beeline", "crew.too-large", max=200))


def test_a_crowd_of_a_hundred_and_twenty_replaces_the_whole_crew():
    changes = resize_crew(DATA, {"count": 120}, imported("demo"))

    engineers = puts(changes, Engineer)
    assert len(engineers) == 120
    assert {"E01", "E120"} <= set(engineers)
    assert not [change for change in changes if isinstance(change, Delete)]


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


NEW_ORDER = {
    "event_id": "ui.new.NEW-100",
    "at": 750,
    "order": {
        "id": "NEW-100",
        "address": "Новая улица, 1",
        "lat": 55.75,
        "lon": 37.62,
        "geocode_quality": "manual",
        "skill": "local",
        "work_type": "Ремонт",
        "duration_min": 45,
        "window_start": "12:00",
        "window_end": "14:00",
    },
}


def test_a_new_order_command_adds_the_order_and_its_event_together():
    changes = add_order(NEW_ORDER, imported("demo"))

    assert [change.record.id for change in changes] == ["NEW-100", "ui.new.NEW-100"]
    assert changes[0].record.fields["window_start"] == 720
    assert changes[0].record.fields["priority"] == "normal"
    assert changes[1] == Put(Event("ui.new.NEW-100", 750, "order-added", {"order_id": "NEW-100"}))


def test_a_matching_new_order_command_can_be_retried():
    view = imported("demo")
    changes = add_order(NEW_ORDER, view)
    fired = FakeView(records=(*view.records, *(change.record for change in changes)))

    assert add_order(NEW_ORDER, fired) == []


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"at": 1440}, "add-order.bad-input"),
        ({"order": {**NEW_ORDER["order"], "priority": "urgent"}}, "add-order.bad-input"),
        ({"order": {**NEW_ORDER["order"], "lat": None}}, "add-order.bad-input"),
        ({"order": {**NEW_ORDER["order"], "id": "NEW:100"}}, "add-order.bad-input"),
        ({"order": {**NEW_ORDER["order"], "window_end": "11:00"}}, "add-order.bad-input"),
        ({"at": 850}, "add-order.window-closed"),
    ],
)
def test_a_bad_new_order_is_refused(change, reason):
    answer = add_order({**NEW_ORDER, **change}, imported("demo"))

    expected = message("data-beeline", reason, order="NEW-100") if reason.endswith("window-closed") else message("data-beeline", reason)
    assert answer == Block(expected)


def test_a_new_order_command_does_not_overwrite_an_existing_order_or_event():
    view = imported("demo")
    changes = add_order(NEW_ORDER, view)
    fired = FakeView(records=(*view.records, *(change.record for change in changes)))

    assert add_order({**NEW_ORDER, "event_id": "ui.other"}, fired) == Block(
        message("data-beeline", "add-order.order-exists", order="NEW-100")
    )
    other_order = {**NEW_ORDER["order"], "id": "NEW-101"}
    assert add_order({**NEW_ORDER, "order": other_order}, fired) == Block(
        message("data-beeline", "add-order.event-exists", event="ui.new.NEW-100")
    )


@pytest.mark.parametrize("value", ["2026-02-30", "2026-2-3", "20261020", "2026-10-20T00:00:00", "abc", 20261020])
def test_an_invalid_day_date_is_refused(value):
    assert update_day({"date": value}, imported("demo")) == Block(message("data-beeline", "day.bad-date"))


def test_a_day_update_keeps_its_clock_and_other_fields():
    view = imported("demo")
    before = view.get(Day, view.day.day_id)

    changed = update_day({"title": " Новый день ", "date": "2026-10-20"}, view)

    assert changed == [Put(replace(before, title="Новый день", date="2026-10-20"))]
