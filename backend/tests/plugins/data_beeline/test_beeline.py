from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from planner.ingest import beeline as legacy_beeline
from planner.ingest import engineers as legacy_engineers
from planner.ingest import geocode as legacy_geocode
from planner.core.timeutil import parse_ru_datetime
from planner.kernel.changes import Block
from planner.kernel.evaluation import Evaluation
from planner.kernel.messages import message
from planner.kernel.records import Day, Engineer, Order
from planner.plugins.data_beeline.records import DaySource
from planner.plugins.data_beeline import beeline
from planner.plugins.data_beeline.systems import explain_geocode, import_beeline_csv

from tests.kernel.fakes import FakeView
from tests.plugins.data_beeline.test_scenario import DATA, VIEW, legacy_engineer, legacy_order, puts

HEADER = "Заявка;Тип заявки BK;Тип заявки HD;Начало;Окончание;Район;Адрес;Статус BK"
OFFICE_ROW = "Адрес офиса;г. Москва, ул Юных Ленинцев, д 83с 4"
OFFLINE = SimpleNamespace(
    **{
        name: lambda address: None
        for name in (
            "dadata",
            "yandex",
            "nominatim_structured",
            "nominatim_no_korpus",
            "photon",
            "nominatim_street_only",
        )
    }
)


def legacy_region(region):
    """Текущая загрузка выгрузки участка: разбор, координаты без сети, состав бригад с seed 42."""
    spec = legacy_beeline.REGION_BY_ID[region]
    synthetic, control = legacy_beeline.find_region_files(spec)
    scenario = legacy_beeline.load_region(synthetic, control, spec=spec)
    legacy_geocode.apply_to_scenario(scenario, OFFLINE, legacy_geocode.Districts(), legacy_geocode.Cache())
    return legacy_engineers.populate(scenario, seed=42, region_id=region)


def export_files(region):
    """Синтетика и контроль участка из data/raw под латинскими именами, как их пропускает база."""
    synthetic, control = legacy_beeline.find_region_files(legacy_beeline.REGION_BY_ID[region])
    return {f"{region}.csv": synthetic.read_bytes(), f"{region}-control.csv": control.read_bytes()}


def without_duration(point, fields):
    """Заявка текущего загрузчика без duration_min: длительность выгрузки считают плагины длительности."""
    return point, {name: value for name, value in fields.items() if name != "duration_min"}


@pytest.mark.parametrize("region", ["vostok", "yugo-vostok", "yugocentr"])
def test_an_export_gives_the_orders_and_the_crew_of_the_current_upload(region, tmp_path):
    changes = import_beeline_csv(DATA, tmp_path, export_files(region), VIEW)
    legacy = legacy_region(region)

    orders, engineers = puts(changes, Order), puts(changes, Engineer)
    [source] = puts(changes, DaySource).values()
    [day] = puts(changes, Day).values()

    assert {order.id: (order.point, dict(order.fields)) for order in orders.values()} == {
        order.id: without_duration(*legacy_order(order)) for order in legacy.orders
    }
    assert {engineer.id: (engineer.name, engineer.mode, dict(engineer.fields)) for engineer in engineers.values()} == {
        engineer.id: legacy_engineer(engineer, legacy) for engineer in legacy.engineers
    }
    assert (source.region, source.date, source.generator_seed) == (region, legacy.date, legacy.meta.generator_seed)
    assert source.control_matched == int(legacy.meta.notes.rsplit("(", 1)[1].split()[0])
    assert day.title == legacy.name
    assert day.fields["office"] == {
        "lat": legacy.office.lat,
        "lon": legacy.office.lon,
        "address": legacy.office.address,
    }


def test_an_export_leaves_the_duration_to_the_duration_plugins(tmp_path):
    orders = puts(import_beeline_csv(DATA, tmp_path, export_files("vostok"), VIEW), Order)

    assert [order.id for order in orders.values() if "duration_min" in order.fields] == []


def export(*rows, header=HEADER, name="day.csv"):
    return {name: "\n".join((header, *rows)).encode("cp1251")}


@pytest.mark.parametrize("legacy", [False, True], ids=["plugin", "legacy"])
def test_an_export_with_orders_on_different_dates_is_refused(legacy, tmp_path):
    files = export(
        OFFICE_ROW,
        "1;Ремонт;Повреждение;17.08.2026 10:00;17.08.2026 12:00;Кузьминки;адрес;Новая",
        "2;Ремонт;Повреждение;18.08.2026 10:00;18.08.2026 12:00;Кузьминки;адрес;Новая",
        name="vostok.csv",
    )
    if legacy:
        path = tmp_path / "vostok.csv"
        path.write_bytes(files["vostok.csv"])
        with pytest.raises(legacy_beeline.IngestError, match="разные даты"):
            legacy_beeline.load_region(path)
    else:
        with pytest.raises(ValueError, match="import.mixed-dates"):
            beeline.read_export(files, beeline.load_rules(DATA / "config" / "normatives.csv"), {})


@pytest.mark.parametrize("legacy", [False, True], ids=["plugin", "legacy"])
@pytest.mark.parametrize("cancelled_first", [False, True], ids=["incident-time", "cancelled-row"])
def test_control_is_attached_before_incident_times_and_cancelled_row_filtering(legacy, cancelled_first, tmp_path):
    first_status = "Отменена" if cancelled_first else "Новая"
    rows = (
        f"1;Глобальная проблема;Авария;17.08.2026 0:01;17.08.2026 23:59;Кузьминки;адрес;{first_status}",
        "2;Глобальная проблема;Авария;17.08.2026 0:01;17.08.2026 23:59;Кузьминки;адрес;Новая",
    )
    control = (
        "1;Глобальная проблема;Авария;17.08.2026 0:01;17.08.2026 23:59;Кузьминки;адрес;Выполнена;Бригада 1",
        "2;Глобальная проблема;Авария;17.08.2026 0:01;17.08.2026 23:59;Кузьминки;адрес;Назначена;Бригада 2",
    )
    files = {
        **export(OFFICE_ROW, *rows, name="vostok.csv"),
        **export(*control, name="control.csv", header=HEADER + ";Бригада"),
    }
    if legacy:
        for name, content in files.items():
            (tmp_path / name).write_bytes(content)
        orders = legacy_beeline.load_region(tmp_path / "vostok.csv", tmp_path / "control.csv").orders
        details = {order.external_id: order.attributes for order in orders}
        starts = [order.window_start_min for order in orders]
    else:
        parsed = beeline.read_export(files, beeline.load_rules(DATA / "config" / "normatives.csv"), {})
        details = {order.fields["external_id"]: order.fields for order in parsed.orders}
        starts = [order.fields["window_start"] for order in parsed.orders]

    assert set(details) == ({"2"} if cancelled_first else {"1", "2"})
    assert details["2"].get("control_status") == "Назначена"
    assert details["2"].get("control_engineer") == "Бригада 2"
    if not cancelled_first:
        assert details["1"].get("control_status") == "Выполнена"
        assert details["1"].get("control_engineer") == "Бригада 1"
    assert all(600 <= start <= 1200 for start in starts)


@pytest.mark.parametrize("parser", [lambda value: beeline.parse_datetime(value, 1), parse_ru_datetime])
@pytest.mark.parametrize("day", ["31.02.2026", "29.02.2026", "31.04.2026", "17.08.0000"])
def test_datetime_parsers_refuse_nonexistent_calendar_dates(parser, day):
    with pytest.raises(ValueError):
        parser(f"{day} 10:00")


@pytest.mark.parametrize("parser", [lambda value: beeline.parse_datetime(value, 1), parse_ru_datetime])
def test_datetime_parsers_keep_valid_leap_days(parser):
    assert parser("29.02.2024 10:00") == ("2024-02-29", 600)


def test_a_seed_in_the_settings_gives_another_crew(tmp_path):
    files = export_files("vostok")

    usual = puts(import_beeline_csv(DATA, tmp_path, files, VIEW), Engineer)
    other = puts(
        import_beeline_csv(DATA, tmp_path, files, FakeView(records=VIEW.records, day=VIEW.day, settings={"seed": 7})),
        Engineer,
    )

    assert set(usual) == set(other) and usual != other


def test_an_address_out_of_the_cache_is_placed_at_its_district_and_explained(tmp_path):
    files = export(
        OFFICE_ROW,
        "1;Ремонт;Повреждение кабеля;17.08.2026 10:00;17.08.2026 12:00;Кузьминки;Нет такой улицы, д. 1;Новая",
    )

    changes = import_beeline_csv(DATA, tmp_path, files, VIEW)
    [order] = puts(changes, Order).values()
    lines = list(explain_geocode(Evaluation(routes={}), FakeView(records=tuple(puts(changes, Order).values()))))

    assert order.fields["geocode_quality"] == "district"
    assert lines[0].order_id == order.id
    assert lines[0].message == message("data-beeline", "geocode.district", district="Кузьминки")


def test_an_order_without_a_work_type_still_takes_its_control_row(tmp_path):
    row = "1;;Подключение;17.08.2026 10:00;17.08.2026 12:00;Кузьминки;Нет такой улицы, д. 1;Выполнена"
    files = {**export(OFFICE_ROW, row, name="vostok.csv"), **export(row, name="vostok-control.csv")}

    changes = import_beeline_csv(DATA, tmp_path, files, VIEW)
    [order] = puts(changes, Order).values()

    assert "work_type" not in order.fields and order.fields["control_status"] == "Выполнена"


@pytest.mark.parametrize(
    ("files", "reason"),
    [
        (
            export(OFFICE_ROW, header="Заявка;Тип заявки BK"),
            message("data-beeline", "import.no-orders", file="day.csv"),
        ),
        (
            export(
                OFFICE_ROW,
                "1;Ремонт;Повреждение;17.08.2026 10:00;17.08.2026 12:00",
                header="Заявка;Тип заявки BK;Тип заявки HD;Начало;Окончание",
            ),
            message("data-beeline", "import.no-column", column="Адрес", file="day.csv"),
        ),
        (
            export(OFFICE_ROW, "1;Ремонт;Повреждение;17.08.2026 23:00;18.08.2026 01:00;Кузьминки;адрес;Новая"),
            message("data-beeline", "import.window-crosses-day", row=1),
        ),
        (
            export(OFFICE_ROW, "1;Ремонт;Повреждение;17.08.2026 18:00;17.08.2026 09:00;Кузьминки;адрес;Новая"),
            message("data-beeline", "import.window-reversed", row=1),
        ),
        (
            export(OFFICE_ROW, "1;Ремонт;Повреждение;завтра;17.08.2026 01:00;Кузьминки;адрес;Новая"),
            message("data-beeline", "import.bad-time", row=1),
        ),
        (
            export("1;Ремонт;Повреждение;17.08.2026 10:00;17.08.2026 12:00;Атлантида;адрес;Новая"),
            message("data-beeline", "import.unknown-region", file="day.csv"),
        ),
        (
            export(
                OFFICE_ROW,
                "1;Ремонт;Повреждение;17.08.2026 10:00;17.08.2026 12:00;Атлантида;адрес;Новая",
                name="vostok.csv",
            ),
            message("data-beeline", "import.geocode-failed", address="адрес"),
        ),
        ({"day.csv": "Order".encode("utf-16")}, message("data-beeline", "import.bad-encoding", file="day.csv")),
        (
            export(OFFICE_ROW, f"1;Ремонт;Повреждение;17.08.2026 10:00;17.08.2026 12:00;Кузьминки;{'д' * 140000}"),
            message("data-beeline", "import.bad-csv", file="day.csv"),
        ),
        ({}, message("data-beeline", "import.empty-file", file="")),
    ],
    ids=[
        "no-orders",
        "no-column",
        "crosses-day",
        "reversed-window",
        "bad-time",
        "unknown-region",
        "no-coordinates",
        "encoding",
        "huge-cell",
        "no-files",
    ],
)
def test_an_export_that_cannot_be_read_is_refused_with_a_reason(files, reason, tmp_path):
    assert import_beeline_csv(DATA, tmp_path, files, VIEW) == Block(reason)


def test_bad_plugin_settings_are_not_reported_as_a_bad_scenario_file(tmp_path):
    view = FakeView(records=VIEW.records, day=VIEW.day, settings={"seed": -1})

    with pytest.raises(ValidationError, match="seed"):
        import_beeline_csv(DATA, tmp_path, export_files("vostok"), view)
