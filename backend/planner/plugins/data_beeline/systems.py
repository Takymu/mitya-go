"""Системы плагина: импорт выгрузки и сценариев в день, список встроенных дней, состав бригад, заготовки, объяснения."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import nullcontext, suppress
from dataclasses import replace
from datetime import date as Date
from pathlib import Path
from typing import Any, Literal, TypeVar

from pydantic import BaseModel, Field, SecretStr, ValidationError

from planner.kernel import FROZEN, KERNEL
from planner.kernel.api import View
from planner.kernel.changes import Block, Change, Delete, Put
from planner.kernel.evaluation import Evaluation, Explanation
from planner.kernel.messages import Message, message
from planner.kernel.records import ORDER_ADDED, Day, Engineer, Event, Order, Point
from planner.kernel.runtime.day import CLOCK_FIELD
from planner.kernel.settings import DEPLOYER_ONLY
from planner.kernel.vocabulary import DAY_MIN, MAX_ENGINEERS, MAX_ORDERS, MAX_SEED
from planner.plugins.data_beeline import beeline, crew, geocode
from planner.plugins.data_beeline.records import DayPresets, DaySource, Preset
from planner.plugins.data_beeline.scenario import OrderIn, ScenarioIn, engineer_record, order_record, place, preset

PLUGIN = "data-beeline"
TIMEZONE = "Europe/Moscow"
DEFAULT_REGION = "vostok"
DEFAULT_SEED = 42
CACHE_FILE = "geocode.json"
R = TypeVar("R")


class Settings(BaseModel):
    """seed состава для выгрузки без инженеров; геокодеры, их ключи и пределы размера дня (docs/data.md) задаёт только деплойер."""

    model_config = FROZEN

    seed: int = Field(default=DEFAULT_SEED, ge=0, le=MAX_SEED)
    geocoders: tuple[Literal["dadata", "yandex", "nominatim", "photon"], ...] = Field(
        default=("dadata", "yandex"), json_schema_extra=DEPLOYER_ONLY
    )
    dadata_key: SecretStr = Field(default=SecretStr(""), json_schema_extra=DEPLOYER_ONLY)
    yandex_key: SecretStr = Field(default=SecretStr(""), json_schema_extra=DEPLOYER_ONLY)
    max_orders: int = Field(default=MAX_ORDERS, ge=1, json_schema_extra=DEPLOYER_ONLY)
    max_engineers: int = Field(default=MAX_ENGINEERS, ge=1, json_schema_extra=DEPLOYER_ONLY)


class AddOrderArgs(BaseModel):
    """Новая обычная заявка и идентификатор её события."""

    model_config = FROZEN

    event_id: str = Field(min_length=1, pattern=r"^[^:\s]+$")
    at: int = Field(ge=0, lt=DAY_MIN, strict=True)
    order: OrderIn


def update_day(args: Mapping[str, Any], view: View) -> Sequence[Change] | Block:
    """Меняет название и дату дня одной записью журнала."""
    title = args.get("title")
    date = args.get("date")
    if title is None and date is None:
        return Block(message(PLUGIN, "day.bad-input"))
    if title is not None and (not isinstance(title, str) or not 0 < len(title.strip()) <= 120):
        return Block(message(PLUGIN, "day.bad-title"))
    if date is not None:
        if not isinstance(date, str) or re.fullmatch(r"\d{4}-\d{2}-\d{2}", date) is None:
            return Block(message(PLUGIN, "day.bad-date"))
        try:
            Date.fromisoformat(date)
        except ValueError:
            return Block(message(PLUGIN, "day.bad-date"))
    day = view.get(Day, view.day.day_id)
    changed = replace(day, title=title.strip() if title is not None else day.title, date=date or day.date)
    return [Put(changed)] if changed != day else []


def import_scenario_json(data_dir: Path, files: Mapping[str, bytes], view: View) -> Sequence[Change] | Block:
    """Сценарий JSON из файла; пустое содержимое это встроенный день с этим именем из data/scenarios."""
    return refused(lambda: scenario_changes(data_dir, files, view))


def import_beeline_csv(
    data_dir: Path, cache_dir: Path, files: Mapping[str, bytes], view: View
) -> Sequence[Change] | Block:
    """Выгрузка Билайна: синтетика первым файлом, контроль вторым; адреса по кэшу, сети и районам, состав по seed."""
    return refused(lambda: export_changes(data_dir, cache_dir, files, view))


def builtin_days(data_dir: Path, args: Mapping[str, Any], view: View) -> list[dict[str, Any]]:
    """Встроенные дни для выбора: демо первым, остальные по названию."""
    days = []
    for name, path in builtin_files(data_dir).items():
        scenario = ScenarioIn.model_validate_json(path.read_bytes())
        config = crew.load_config(data_dir / "config" / "engineers.yaml", config_region(scenario.id))
        days.append(
            {
                "id": name,
                "title": scenario.name,
                "date": scenario.date,
                "orders": len(scenario.orders),
                "engineers": len(scenario.engineers),
                "engineers_min": crew.min_count(config),
                "presets": len(scenario.events),
            }
        )
    return sorted(days, key=lambda day: (day["id"] != "demo", day["title"]))


def resize_crew(data_dir: Path, args: Mapping[str, Any], view: View) -> Sequence[Change] | Block:
    """Новый синтетический состав из count бригад вместо прежнего; вне минимума участка и max_engineers деплойера это отказ."""
    source = attached(view, DaySource)
    region = source.region if source else DEFAULT_REGION
    config = crew.load_config(data_dir / "config" / "engineers.yaml", region)
    minimum = crew.min_count(config)
    count, seed = args.get("count"), args.get("seed")
    if not isinstance(count, int) or count < minimum:
        return Block(message(PLUGIN, "crew.too-small", min=minimum, cars=config.min_cars))
    maximum = Settings.model_validate(view.settings).max_engineers
    if count > maximum:
        return Block(message(PLUGIN, "crew.too-large", max=maximum))
    if not isinstance(seed, int):
        seed = (source.generator_seed if source else None) or DEFAULT_SEED
    orders = sorted(view.all(Order), key=lambda order: order.id)
    today = view.get(Day, view.day.day_id)
    office = (today.fields.get("office") if today else None) or {}
    made = refused(lambda: crew.generate(replace(config, count=count), seed, orders, work_of(data_dir, orders), office))
    if isinstance(made, Block):
        return made
    engineers, used = made
    engineers = staffed(engineers, (source.workforce if source else "") or DEFAULT_REGION)
    kept = {engineer.id for engineer in engineers}
    gone = [Delete(Engineer, engineer.id) for engineer in view.all(Engineer) if engineer.id not in kept]
    changed = [Put(replace(source, generator_seed=used))] if source else []
    return [*gone, *map(Put, engineers), *changed]


def fire_preset(args: Mapping[str, Any], view: View) -> Sequence[Change] | Block:
    """Заготовка дня по номеру: новая заявка и событие базы; заявка уже в дне или с закрытым окном это отказ."""
    presets = attached(view, DayPresets)
    index = args.get("index")
    if not (presets and isinstance(index, int) and 0 <= index < len(presets.presets)):
        return Block(message(PLUGIN, "preset.unknown", index=str(index)))
    chosen: Preset = presets.presets[index]
    if chosen.order and view.get(Order, chosen.order.id):
        return Block(message(PLUGIN, "preset.order-exists", order=chosen.order.id))
    if chosen.order and chosen.order.fields["window_end"] < chosen.at:
        return Block(message(PLUGIN, "preset.window-closed", order=chosen.order.id))
    event = Event(id=f"{PLUGIN}.preset-{index}", at=chosen.at, kind=chosen.kind, data=dict(chosen.data))
    return [*([Put(chosen.order)] if chosen.order else []), Put(event)]


def add_order(args: Mapping[str, Any], view: View) -> Sequence[Change] | Block:
    """Создаёт обычную заявку и событие её поступления одним действием."""
    try:
        given = AddOrderArgs.model_validate(args)
    except ValidationError:
        return Block(message(PLUGIN, "add-order.bad-input"))
    if ":" in given.order.id or given.order.priority != "normal":
        return Block(message(PLUGIN, "add-order.bad-input"))
    order = order_record(given.order)
    if order.point is None:
        return Block(message(PLUGIN, "add-order.bad-input"))
    event = Event(given.event_id, given.at, ORDER_ADDED, {"order_id": order.id})
    existing_order = view.get(Order, order.id)
    existing_event = view.get(Event, event.id)
    if existing_order == order and existing_event == event:
        return []
    if existing_order is not None:
        return Block(message(PLUGIN, "add-order.order-exists", order=order.id))
    if existing_event is not None:
        return Block(message(PLUGIN, "add-order.event-exists", event=event.id))
    if order.fields["window_end"] < event.at:
        return Block(message(PLUGIN, "add-order.window-closed", order=order.id))
    return [Put(order), Put(event)]


def explain_geocode(evaluation: Evaluation, view: View) -> Iterator[Explanation]:
    """Строка о приблизительном адресе для заявок, найденных по улице или по центру района."""
    for order in view.all(Order):
        quality = order.fields.get("geocode_quality")
        if quality == "district":
            text = message(PLUGIN, "geocode.district", district=str(order.fields.get("district", "")))
            yield Explanation(text, order_id=order.id, topic="address")
        elif quality == "street":
            yield Explanation(message(PLUGIN, "geocode.street"), order_id=order.id, topic="address")


def scenario_changes(data_dir: Path, files: Mapping[str, bytes], view: View) -> list[Change]:
    """Записи дня из сценария файла или встроенного дня."""
    name, content = first_file(files)
    builtin = builtin_files(data_dir)
    if not content and name not in builtin:
        raise ValueError(message(PLUGIN, "import.empty-file", file=name))
    scenario = ScenarioIn.model_validate_json(content or builtin[name].read_bytes())
    added = sum(event.type in ("urgent_order", "new_order") for event in scenario.events)
    check_counts(len(scenario.orders) + added, len(scenario.engineers), view)
    source = DaySource(
        id=view.day.day_id,
        source="scenario-json" if content else "builtin",
        file=name,
        date=scenario.date,
        region=config_region(scenario.id),
        workforce="vostok" if scenario.id == "demo" else scenario.id,
        generator_seed=scenario.meta.generator_seed,
    )
    return day_changes(
        view,
        scenario.name,
        place(scenario.office),
        [order_record(order) for order in scenario.orders],
        [engineer_record(engineer) for engineer in scenario.engineers],
        source,
        tuple(preset(event) for event in scenario.events),
    )


def export_changes(data_dir: Path, cache_dir: Path, files: Mapping[str, bytes], view: View) -> list[Change]:
    """Записи дня из выгрузки: разбор, координаты офиса и заявок, синтетический состав и машины для подключений."""
    name, _ = first_file(files)
    builtin = builtin_files(data_dir)
    known = {
        region.id: ScenarioIn.model_validate_json(builtin[region.id].read_bytes())
        for region in beeline.REGIONS
        if region.id in builtin
    }
    export = beeline.read_export(files, beeline.load_rules(data_dir / "config" / "normatives.csv"), known)
    check_counts(len(export.orders), 0, view)
    settings = Settings.model_validate(view.settings)
    office, orders = geocoded(export, data_dir, cache_dir, settings, view)
    config = crew.load_config(data_dir / "config" / "engineers.yaml", export.region.id)
    engineers, used = crew.generate(config, settings.seed, orders, work_of(data_dir, orders), office)
    source = DaySource(
        id=view.day.day_id,
        source="beeline-csv",
        file=name,
        date=export.date,
        region=export.region.id,
        workforce=export.region.id,
        generator_seed=used,
        control_matched=export.control_matched,
    )
    with_cars = crew.with_required_cars(orders, used, config.required_transport_share)
    return day_changes(view, export.title, office, with_cars, engineers, source)


def geocoded(
    export: beeline.Export, data_dir: Path, cache_dir: Path, settings: Settings, view: View
) -> tuple[dict[str, Any], list[Order]]:
    """Офис и заявки с координатами: кэш, геокодеры по сети, центр района; найденное по сети идёт в кэш плагина."""
    known = {**geocode.load_cache(data_dir / "cache" / CACHE_FILE), **geocode.load_cache(cache_dir / CACHE_FILE)}
    districts = geocode.load_districts(data_dir / "config" / "districts.csv")
    names = providers(settings)
    learned: dict[str, geocode.Located] = {}

    def find(
        address: str, district: str, online: geocode.Online | None, office: geocode.Coords | None
    ) -> geocode.Located:
        """Координаты адреса с отменой перед поиском по сети; найденное по сети запоминается."""
        if online and view.cancel.is_set():
            raise ValueError(message(KERNEL, "cancelled"))
        found = geocode.locate(address, district, {**known, **learned}, districts, online, office)
        if found is None:
            raise ValueError(message(PLUGIN, "import.geocode-failed", address=address))
        if known.get(address.strip()) != found and found.quality != "district":
            learned[address.strip()] = found
        return found

    with geocode.http_client() if names else nullcontext() as client:
        keys = (settings.dadata_key.get_secret_value(), settings.yandex_key.get_secret_value())
        online = geocode.Online(client, names, *keys) if names else None
        try:
            office = find(export.office, "", online, None)
            orders = []
            for done, order in enumerate(export.orders, start=1):
                address = order.fields.get("address", "")
                found = find(address, order.fields.get("district", ""), online, (office.lat, office.lon))
                point = Point(found.lat, found.lon, address)
                orders.append(replace(order, point=point, fields={**order.fields, "geocode_quality": found.quality}))
                if online:
                    total = len(export.orders)
                    view.report(done / total, message(PLUGIN, "import.geocoding", done=done, total=total))
        finally:
            if learned:
                with suppress(OSError):
                    geocode.save_cache(cache_dir / CACHE_FILE, learned)
    return {"lat": office.lat, "lon": office.lon, "address": export.office}, orders


def providers(settings: Settings) -> tuple[str, ...]:
    """Геокодеры по сети из настроек деплойера: DaData и Яндекс только с ключом."""
    keys = {"dadata": settings.dadata_key.get_secret_value(), "yandex": settings.yandex_key.get_secret_value()}
    return tuple(name for name in settings.geocoders if name not in keys or keys[name])


def day_changes(
    view: View,
    title: str,
    office: Mapping[str, Any],
    orders: Sequence[Order],
    engineers: Sequence[Engineer],
    source: DaySource,
    presets: tuple[Preset, ...] = (),
) -> list[Change]:
    """День с офисом и поясом, заявки, инженеры, источник и заготовки; id с ":" или повтор id это отказ."""
    added = [preset.order for preset in presets if preset.order]
    check_counts(len(orders) + len(added), len(engineers), view)
    colon = next((record.id for record in (*orders, *engineers, *added) if ":" in record.id), None)
    if colon:
        raise ValueError(message(PLUGIN, "import.bad-id", id=colon))
    twin = repeated(order.id for order in (*orders, *added)) or repeated(engineer.id for engineer in engineers)
    if twin:
        raise ValueError(message(PLUGIN, "import.duplicate-id", id=twin))
    today = view.get(Day, view.day.day_id)
    day = replace(
        today,
        date=source.date,
        folder=region_name(source.region),
        title=today.title or title,
        fields={**today.fields, "office": dict(office), "timezone": TIMEZONE, CLOCK_FIELD: 0},
    )
    crew_of_day = staffed(engineers, source.workforce)
    return [Put(day), *map(Put, orders), *map(Put, crew_of_day), Put(source), Put(DayPresets(day.id, presets))]


def check_counts(orders: int, engineers: int, view: View) -> None:
    """Пределы размера дня из настроек деплойера до геокодирования, публикации и расчёта матриц."""
    settings = Settings.model_validate(view.settings)
    if orders > settings.max_orders:
        raise ValueError(message(PLUGIN, "import.too-many-orders", max=settings.max_orders))
    if engineers > settings.max_engineers:
        raise ValueError(message(PLUGIN, "crew.too-large", max=settings.max_engineers))


def repeated(ids: Iterable[str]) -> str | None:
    """Первый id, который встречается больше одного раза."""
    return next((item for item, count in Counter(ids).items() if count > 1), None)


def staffed(engineers: Sequence[Engineer], workforce: str) -> tuple[Engineer, ...]:
    """Инженеры с полем workforce_id: своё из данных, иначе штат дня, как core/personnel.prepare_ratings."""
    return tuple(
        replace(engineer, fields={**engineer.fields, "workforce_id": engineer.fields.get("workforce_id") or workforce})
        for engineer in engineers
    )


def work_of(data_dir: Path, orders: Sequence[Order]) -> dict[str, int]:
    """Минуты работы заявок для спроса на навыки: поле duration_min, без него норматив типа заявки."""
    rules = beeline.load_rules(data_dir / "config" / "normatives.csv")
    return {
        order.id: order.fields.get("duration_min")
        or beeline.classify(rules, order.fields.get("work_type", ""), order.fields.get("hd_type", "")).duration_min
        for order in orders
    }


def attached(view: View, kind: type[R]) -> R | None:
    """Запись плагина при дне по виду: перезапуск дня копирует её с id прежнего дня."""
    return next(iter(view.all(kind)), None)


def builtin_files(data_dir: Path) -> dict[str, Path]:
    """Встроенные дни плагина: файлы data/scenarios по имени без расширения."""
    return {path.stem: path for path in sorted((data_dir / "scenarios").glob("*.json"))}


def config_region(scenario_id: str) -> str:
    """Участок справочника бригад для сценария; для чужого набора это DEFAULT_REGION."""
    region = re.sub(r"-\d+$", "", scenario_id)
    return region if region in {item.id for item in beeline.REGIONS} else DEFAULT_REGION


def region_name(region_id: str) -> str | None:
    """Название участка справочника по id; у чужого id папки нет."""
    return next((region.name for region in beeline.REGIONS if region.id == region_id), None)


def first_file(files: Mapping[str, bytes]) -> tuple[str, bytes]:
    """Первый файл запроса; без файлов это отказ."""
    if not files:
        raise ValueError(message(PLUGIN, "import.empty-file", file=""))
    return next(iter(files.items()))


def refused(produce: Callable[[], Any]) -> Any:
    """Итог produce; ValueError с Message и ошибка схемы сценария становятся Block с причиной и местом в файле."""
    try:
        return produce()
    except ValidationError as error:
        if error.title != ScenarioIn.__name__:
            raise
        where = ".".join(map(str, error.errors()[0]["loc"]))
        return Block(message(PLUGIN, "import.bad-json", detail=where) if where else message(PLUGIN, "import.not-json"))
    except ValueError as error:
        if error.args and isinstance(error.args[0], Message):
            return Block(error.args[0])
        raise
