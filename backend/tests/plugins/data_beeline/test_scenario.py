import json
import math
import operator
import time
from functools import reduce
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from planner.core.personnel import workforce_id
from planner.ingest import store as legacy_store
from planner.kernel.changes import Block, Put
from planner.kernel.manifest import Manifest
from planner.kernel.messages import message
from planner.kernel.records import Day, Engineer, Order, Point
from planner.kernel.runtime import commands, http, loader
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime
from planner.kernel.settings import Layer
from planner.plugins.data_beeline.records import DayPresets, DaySource
from planner.plugins.data_beeline.systems import builtin_days, import_scenario_json

from tests.kernel.fakes import FakeView, empty_day

DATA = Path(__file__).parents[4] / "data"
DAY = Day(id="d1", date="2026-10-19")
VIEW = FakeView(records=(DAY,), day=empty_day("d1"))


def puts(changes, kind):
    """Записи вида kind из изменений по id."""
    return {
        change.record.id: change.record
        for change in changes
        if isinstance(change, Put) and isinstance(change.record, kind)
    }


def minutes(hhmm):
    hours, mins = hhmm.split(":")
    return int(hours) * 60 + int(mins)


def legacy_order(order):
    """Заявка текущего загрузчика в виде записи базы по таблице полей fit/data-ui.md."""
    extra = order.attributes
    point = Point(order.lat, order.lon, order.address) if order.lat is not None else None
    return point, kept(
        {
            "external_id": order.external_id,
            "address": order.address,
            "address_normalized": order.address_normalized,
            "district": order.district,
            "work_type": order.work_type,
            "hd_type": order.description,
            "window_start": order.window_start_min,
            "window_end": order.window_end_min,
            "skill": order.skill.value,
            "priority": order.priority.value,
            "priority_tier": order.priority_tier,
            "normative": extra.get("normative"),
            "duration_min": order.duration_min,
            "required_mode": order.required_transport.value if order.required_transport else None,
            "geocode_quality": order.geocode_quality.value,
            "connection": extra.get("connection"),
            "gigabit": extra.get("gigabit"),
            "reported_at": minutes(extra["reported_at"]) if "reported_at" in extra else None,
            "reported_live": extra.get("reported_live"),
            "control_status": extra.get("control_status"),
            "control_engineer": extra.get("control_engineer"),
        }
    )


def legacy_engineer(engineer, scenario):
    """Инженер текущего загрузчика в виде записи базы, штат по правилу core/personnel."""
    return (
        engineer.name,
        engineer.transport.value,
        kept(
            {
                "skills": [skill.value for skill in engineer.skills],
                "shift_start": engineer.shift_start_min,
                "shift_end": engineer.shift_end_min,
                "start": spot(engineer.start),
                "home": spot(engineer.home) if engineer.home else None,
                "workforce_id": engineer.workforce_id or workforce_id(scenario),
            }
        ),
    )


def spot(point):
    return {"lat": point.lat, "lon": point.lon, "address": point.address}


def kept(values):
    return {name: value for name, value in values.items() if value is not None and value != ""}


@pytest.mark.parametrize("name", ["demo", "stage2-demo", "vostok", "yugo-vostok", "yugocentr"])
def test_a_builtin_day_has_the_orders_engineers_windows_and_durations_of_the_current_loader(name):
    changes = import_scenario_json(DATA, {name: b""}, VIEW)
    legacy = legacy_store.load(name)

    orders, engineers = puts(changes, Order), puts(changes, Engineer)

    assert {order.id: (order.point, dict(order.fields)) for order in orders.values()} == {
        order.id: legacy_order(order) for order in legacy.orders
    }
    assert {engineer.id: (engineer.name, engineer.mode, dict(engineer.fields)) for engineer in engineers.values()} == {
        engineer.id: legacy_engineer(engineer, legacy) for engineer in legacy.engineers
    }


def test_the_demo_day_keeps_the_office_the_source_and_the_presets():
    changes = import_scenario_json(DATA, {"demo": b""}, VIEW)
    legacy = legacy_store.load("demo")

    [day] = puts(changes, Day).values()
    [source] = puts(changes, DaySource).values()
    [presets] = puts(changes, DayPresets).values()

    assert day.id == "d1" and day.date == "2026-08-17" and day.folder == "Восток" and day.title == legacy.name
    assert day.fields["office"] == {
        "lat": legacy.office.lat,
        "lon": legacy.office.lon,
        "address": legacy.office.address,
    }
    assert (source.id, source.source, source.date, source.region) == ("d1", "builtin", legacy.date, "vostok")
    assert [(preset.at, preset.kind, dict(preset.data)) for preset in presets.presets] == [
        (minutes("12:30"), "order-added", {"order_id": "SOS-067"}),
        (minutes("11:10"), "order-cancelled", {"order_id": "V-011"}),
        (minutes("13:00"), "engineer-unavailable", {"engineer_id": "E10"}),
    ]
    urgent = presets.presets[0].order.fields
    assert (urgent["skill"], urgent["priority"], urgent["reported_at"], urgent["reported_live"]) == (
        "emergency",
        "urgent",
        minutes("12:30"),
        True,
    )


def test_an_uploaded_scenario_file_is_read_like_a_builtin_one():
    content = (DATA / "scenarios" / "stage2-demo.json").read_bytes()

    uploaded = import_scenario_json(DATA, {"my-day.json": content}, VIEW)
    builtin = import_scenario_json(DATA, {"stage2-demo": b""}, VIEW)

    assert puts(uploaded, Order) == puts(builtin, Order)
    assert puts(uploaded, DaySource)["d1"].source == "scenario-json"


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (b"", message("data-beeline", "import.empty-file", file="secret")),
        (b"{not json", message("data-beeline", "import.not-json")),
        (b'{"id": "x"}', message("data-beeline", "import.bad-json", detail="name")),
    ],
    ids=["unknown-builtin", "broken-json", "missing-keys"],
)
def test_a_file_that_is_not_a_scenario_is_refused_with_a_reason(content, reason):
    assert import_scenario_json(DATA, {"secret": content}, VIEW) == Block(reason)


def stage2_demo_with(path, value):
    """Сценарий stage2-demo.json со значением value по пути path."""
    scenario = json.loads((DATA / "scenarios" / "stage2-demo.json").read_text(encoding="utf-8"))
    *parents, last = path
    reduce(operator.getitem, parents, scenario)[last] = value
    return json.dumps(scenario).encode()


@pytest.mark.parametrize("value", ["2026-02-31", "2026-02-29", "2026-04-31", "not-a-date"])
def test_scenario_dates_must_exist_in_the_calendar(value):
    answer = import_scenario_json(DATA, {"day.json": stage2_demo_with(("date",), value)}, VIEW)

    assert answer == Block(message("data-beeline", "import.bad-json", detail="date"))


@pytest.mark.parametrize("value", ["17.08.2026", "2026-08-17"])
def test_scenario_dates_are_normalized_to_iso(value):
    changes = import_scenario_json(DATA, {"day.json": stage2_demo_with(("date",), value)}, VIEW)

    assert puts(changes, Day)["d1"].date == "2026-08-17"


@pytest.mark.parametrize(
    ("path", "value", "detail"),
    [
        (("orders", 0, "lat"), math.nan, "orders.0.lat"),
        (("orders", 0, "lat"), 1000, "orders.0.lat"),
        (("orders", 0, "lon"), math.inf, "orders.0.lon"),
        (("office", "lat"), 1000, "office.lat"),
        (("engineers", 0, "start", "lat"), math.nan, "engineers.0.start.lat"),
        (("orders", 0, "skill"), "repair", "orders.0.skill"),
        (("orders", 0, "window_start"), "24:00", "orders.0.window_start"),
        (("orders", 0, "window_start"), "23:00", "orders.0"),
        (("orders", 0, "duration_min"), 10**9, "orders.0.duration_min"),
        (("engineers", 0, "shift_start"), "23:00", "engineers.0"),
        (("events", 0, "time"), "24:00", "events.0.urgent_order.time"),
        (("orders", 0, "attributes"), {"entrances": 0}, "orders.0.attributes.entrances"),
        (("orders", 0, "attributes"), {"apartments": 100000}, "orders.0.attributes.apartments"),
        (("orders", 0, "attributes"), {"wiring": "aluminium"}, "orders.0.attributes.wiring"),
        (("engineers", 0, "start_modes"), ["garage"], "engineers.0.start_modes.0"),
    ],
    ids=[
        "nan-lat",
        "lat-out-of-range",
        "infinite-lon",
        "office-out-of-range",
        "nan-start",
        "unknown-skill",
        "window-from-midnight",
        "reversed-window",
        "endless-work",
        "reversed-shift",
        "event-at-midnight",
        "no-entrances",
        "too-many-apartments",
        "unknown-wiring",
        "unknown-start-mode",
    ],
)
def test_a_value_out_of_its_range_is_refused_with_its_place_in_the_file(path, value, detail):
    answer = import_scenario_json(DATA, {"day.json": stage2_demo_with(path, value)}, VIEW)

    assert answer == Block(message("data-beeline", "import.bad-json", detail=detail))


def test_an_id_with_a_colon_is_refused():
    content = (DATA / "scenarios" / "stage2-demo.json").read_text(encoding="utf-8").replace('"S-A"', '"S:A"')

    answer = import_scenario_json(DATA, {"day.json": content.encode()}, VIEW)

    assert answer == Block(message("data-beeline", "import.bad-id", id="S:A"))


@pytest.mark.parametrize(
    ("path", "value"),
    [(("orders", 1, "id"), "S-A"), (("engineers", 1, "id"), "S-LEAD"), (("events", 0, "order", "id"), "S-A")],
    ids=["order", "engineer", "preset-order"],
)
def test_a_number_used_twice_in_the_file_is_refused(path, value):
    answer = import_scenario_json(DATA, {"day.json": stage2_demo_with(path, value)}, VIEW)

    assert answer == Block(message("data-beeline", "import.duplicate-id", id=value))


def test_the_builtin_list_names_every_scenario_with_the_demo_first_and_the_rest_by_title():
    days = builtin_days(DATA, {}, VIEW)

    assert [day["id"] for day in days] == [
        "demo", "vostok", "vostok-20260928", "vostok-20260929", "stage2-demo",
        "yugo-vostok", "yugo-vostok-20260928", "yugo-vostok-20260929", "yugocentr", "yugocentr-20260928",
    ]
    assert days[0] == {
        "id": "demo",
        "title": "Демонстрационный день",
        "date": "2026-08-17",
        "orders": 66,
        "engineers": 12,
        "engineers_min": 6,
        "presets": 3,
    }


@pytest.fixture
def served(tmp_path):
    """Клиент HTTP базы с одним плагином data-beeline и его хранилище."""
    deployer = Layer(name="deployer", plugins=("data-beeline",))
    registry = loader.load(deployer.plugins, deployer, DATA, tmp_path / "cache")
    store = open_store(tmp_path / "store", registry.record_types())
    runtime = Runtime(
        store=store, registry=lambda _: registry, deployer=deployer, clock=lambda: "2026-10-19T08:00:00+03:00"
    )
    app = FastAPI()
    app.include_router(http.router(runtime, commands.operations(runtime)))
    return TestClient(app, headers={"X-Session": "s1"}), store


def imported(client, content):
    """Итог операции импорта файла сценария через HTTP базы."""
    started = client.post("/api/imports/data-beeline.scenario-json", files=[("files", ("day.json", content))])
    deadline = time.monotonic() + 5
    while (operation := client.get(f"/api/operations/{started.json()['id']}").json())["state"] == "running":
        assert time.monotonic() < deadline
        time.sleep(0.01)
    return operation


def test_house_features_pass_through_to_order_fields(served):
    client, store = served
    house = {"floor": 12, "elevator": False, "entrances": 5, "apartments": 120, "wiring": "complex"}

    operation = imported(client, stage2_demo_with(("orders", 0, "attributes"), house))

    [today] = store.days()
    fields = store.records(today.id).get(Order, "S-A").fields
    assert operation["state"] == "done", operation["message"]
    assert {name: fields[name] for name in house} == house


def test_start_modes_reach_engineer_fields(served):
    client, store = served

    operation = imported(client, stage2_demo_with(("engineers", 0, "start_modes"), ["office", "home"]))

    [today] = store.days()
    records = store.records(today.id)
    assert operation["state"] == "done", operation["message"]
    assert records.get(Engineer, "S-LEAD").fields["start_modes"] == ["office", "home"]
    assert "start_modes" not in records.get(Engineer, "S-CONNECT").fields


def test_out_of_range_floor_refuses_the_whole_import(served):
    client, store = served

    operation = imported(client, stage2_demo_with(("orders", 1, "attributes"), {"floor": -3}))

    assert operation["state"] == "failed"
    reason = message("data-beeline", "import.bad-json", detail="orders.1.attributes.floor")
    assert operation["message"] == reason.model_dump()
    assert store.days() == ()


def test_empty_start_modes_refuse_the_whole_import(served):
    client, store = served

    operation = imported(client, stage2_demo_with(("engineers", 0, "start_modes"), []))

    assert operation["state"] == "failed"
    reason = message("data-beeline", "import.bad-json", detail="engineers.0.start_modes")
    assert operation["message"] == reason.model_dump()
    assert store.days() == ()


HOUSE_AND_START = Manifest(
    id="house-and-start",
    version="1.0.0",
    contract="1.0",
    fields={
        "order": {
            **{name: {"type": "integer"} for name in ("floor", "entrances", "apartments")},
            "elevator": {"type": "boolean"},
            "wiring": {"type": "string"},
        },
        "engineer": {"start_modes": {"type": "array", "items": {"type": "string"}}},
    },
)


def test_house_and_start_fields_fit_the_duration_and_start_plugins(tmp_path):
    """Поля дома и режимов старта совпадают по типам с полями, которые объявят duration-variable и start-home."""
    plugins = ("data-beeline", "duration-normative", "duration-variable", "start-home")

    registry = loader.load(plugins, None, DATA, tmp_path / "cache")
    statuses = loader.resolve([*(status.manifest for status in registry.statuses.values()), HOUSE_AND_START])

    assert [(status.manifest.id, status.enabled, status.reasons) for status in statuses] == [
        (plugin, True, ()) for plugin in (*plugins, HOUSE_AND_START.id)
    ]
