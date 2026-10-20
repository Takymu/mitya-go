"""Выгрузка Билайна: CSV в UTF-8 или cp1251 с разделителем ";", "," или табуляцией, перенос ingest/beeline.py."""

from __future__ import annotations

import csv
import hashlib
import io
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from functools import cache
from pathlib import Path

from planner.kernel.messages import message
from planner.kernel.records import Order, is_emergency
from planner.plugins.data_beeline.address import normalize
from planner.plugins.data_beeline.scenario import ScenarioIn, present

PLUGIN = "data-beeline"
ENCODINGS = ("utf-8-sig", "cp1251")
DELIMITERS = (";", ",", "\t")
OFFICE_PREFIX = "адрес оф"
CANCELLED_STATUS = "отменена"
FULL_DAY_WINDOW_MIN = 20 * 60
INCIDENT_HOURS = (10 * 60, 20 * 60)
INCIDENT_SEED = 42
DATETIME = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})\s+(\d{1,2}):(\d{2})$")
COLUMNS = {
    "external_id": "Заявка",
    "work_type": "Тип заявки BK",
    "hd_type": "Тип заявки HD",
    "start": "Начало",
    "end": "Окончание",
    "district": "Район",
    "address": "Адрес",
    "connection": "Подключение",
    "gigabit": "Гигабитное подключение",
    "status": "Статус BK",
    "brigade": "Бригада",
}
REQUIRED = ("work_type", "hd_type", "start", "end", "address")


@dataclass(frozen=True)
class Region:
    """Участок выгрузки: id встроенного сценария и справочника бригад, название, префикс номеров заявок."""

    id: str
    name: str
    code: str


REGIONS = (
    Region("vostok", "Восток", "V"),
    Region("yugo-vostok", "Юго-Восток", "YV"),
    Region("yugocentr", "Югоцентр", "YC"),
)


@dataclass(frozen=True)
class Norm:
    """Норматив типа заявки: навык, минуты работы и документов, приоритет и его ярус."""

    skill: str
    tech_min: int
    docs_min: int
    priority: str
    priority_tier: int
    name: str

    @property
    def duration_min(self) -> int:
        """Минуты работы по нормативу."""
        return self.tech_min + self.docs_min


@dataclass(frozen=True)
class Rule:
    """Строка справочника нормативов: тип работ целиком, подстрока типа HD, норматив."""

    work_type: str
    hd_match: str
    norm: Norm


@dataclass(frozen=True)
class Export:
    """Разобранная выгрузка: участок, дата, название дня, адрес офиса, заявки без координат, совпавший контроль."""

    region: Region
    date: str
    title: str
    office: str
    orders: tuple[Order, ...]
    control_matched: int | None


@cache
def load_rules(path: Path) -> tuple[Rule, ...]:
    """Справочник нормативов config/normatives.csv, строки с # пропускаются."""
    with path.open(encoding="utf-8", newline="") as handle:
        rows = [line for line in handle if not line.lstrip().startswith("#")]
    rules = tuple(
        Rule(
            work_type=row["work_type"].strip().casefold(),
            hd_match=row["hd_match"].strip().casefold(),
            norm=Norm(
                skill=row["skill"].strip(),
                tech_min=int(row["tech_min"]),
                docs_min=int(row["docs_min"]),
                priority=row["priority"].strip(),
                priority_tier=int(row["priority_tier"]),
                name=row["normative_name"].strip(),
            ),
        )
        for row in csv.DictReader(rows, delimiter=";")
    )
    if not rules:
        raise ValueError(f"пустой справочник нормативов: {path}")
    return rules


def classify(rules: Sequence[Rule], work_type: str, hd_type: str) -> Norm:
    """Норматив первого правила сверху с тем же типом работ и подстрокой типа HD; * подходит любому."""
    work, hd = (work_type or "").strip().casefold(), (hd_type or "").strip().casefold()
    for rule in rules:
        if rule.work_type in ("*", work) and (rule.hd_match == "*" or rule.hd_match in hd):
            return rule.norm
    raise ValueError(f"нет правила для ({work_type!r}, {hd_type!r}), в справочнике нужна строка *;*")


def read_export(files: Mapping[str, bytes], rules: Sequence[Rule], known: Mapping[str, ScenarioIn]) -> Export:
    """Синтетика первым файлом, контроль вторым; known это встроенные сценарии участков по id."""
    (name, content), *rest = files.items()
    header, rows = read_rows(name, content)
    order_rows, office = split_office(rows)
    if not order_rows:
        raise ValueError(message(PLUGIN, "import.no-orders", file=name))
    index = columns(header)
    missing = next((key for key in REQUIRED if index[key] is None), None)
    if missing:
        raise ValueError(message(PLUGIN, "import.no-column", column=COLUMNS[missing], file=name))
    region = guess_region(name, [cell(row, index["district"]) for row in order_rows], known)
    if not office and region.id not in known:
        raise ValueError(message(PLUGIN, "import.no-office", file=name))
    parsed = [parse_order(row, index, region, number, rules) for number, row in enumerate(order_rows, start=1)]
    date = next((day for _, day in parsed if day), "")
    if any(day != date for _, day in parsed):
        raise ValueError(message(PLUGIN, "import.mixed-dates", file=name))
    orders = tuple(order for order, _ in parsed)
    orders, matched = with_control(orders, *rest[0]) if rest else (orders, None)
    orders = tuple(
        with_incident_time(order)
        for order, row in zip(orders, order_rows, strict=True)
        if cell(row, index["status"]).casefold() != CANCELLED_STATUS
    )
    return Export(
        region=region,
        date=date,
        title=region.name if office else f"{region.name} {'.'.join(reversed(date.split('-')))}",
        office=office or known[region.id].office.address,
        orders=orders,
        control_matched=matched,
    )


def read_rows(name: str, content: bytes) -> tuple[list[str], list[list[str]]]:
    """Заголовок и непустые строки файла; ошибка разбора CSV это отказ."""
    text = decode(name, content)
    first = text.lstrip().splitlines()[0] if text.strip() else ""
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=max(DELIMITERS, key=first.count))
    try:
        rows = [row for row in reader if any(value.strip() for value in row)]
    except csv.Error as error:
        raise ValueError(message(PLUGIN, "import.bad-csv", file=name)) from error
    if not rows:
        raise ValueError(message(PLUGIN, "import.empty-file", file=name))
    return [value.strip() for value in rows[0]], rows[1:]


def decode(name: str, content: bytes) -> str:
    """Текст в UTF-8 или Windows-1251."""
    for encoding in ENCODINGS:
        try:
            text = content.decode(encoding)
        except UnicodeDecodeError:
            continue
        if "\x00" not in text:
            return text
    raise ValueError(message(PLUGIN, "import.bad-encoding", file=name))


def split_office(rows: Sequence[Sequence[str]]) -> tuple[list[Sequence[str]], str]:
    """Строки заявок (первая ячейка число) и адрес офиса из служебной строки."""
    orders = [row for row in rows if row and row[0].strip().isdigit()]
    offices = [cell(row, 1) for row in rows if row and row[0].strip().casefold().startswith(OFFICE_PREFIX)]
    return orders, offices[-1] if offices else ""


def columns(header: Sequence[str]) -> dict[str, int | None]:
    """Номер колонки по ключу; регистр и раскладка B/В не важны."""
    normalized = [name.strip().casefold().replace("в", "b") for name in header]
    wanted = {key: title.strip().casefold().replace("в", "b") for key, title in COLUMNS.items()}
    return {key: normalized.index(title) if title in normalized else None for key, title in wanted.items()}


def cell(row: Sequence[str], index: int | None) -> str:
    """Ячейка строки или пустая строка."""
    return row[index].strip() if index is not None and index < len(row) else ""


def parse_order(
    row: Sequence[str], index: Mapping[str, int | None], region: Region, number: int, rules: Sequence[Rule]
) -> tuple[Order, str]:
    """Заявка строки без координат и дата её окна; окно через полночь или задом наперёд это отказ."""
    work_type, hd_type = cell(row, index["work_type"]), cell(row, index["hd_type"])
    norm = classify(rules, work_type, hd_type)
    start_date, window_start = parse_datetime(cell(row, index["start"]), number)
    end_date, window_end = parse_datetime(cell(row, index["end"]), number)
    if end_date != start_date:
        raise ValueError(message(PLUGIN, "import.window-crosses-day", row=number))
    if window_end < window_start:
        raise ValueError(message(PLUGIN, "import.window-reversed", row=number))
    gigabit = cell(row, index["gigabit"])
    order = Order(
        id=f"{region.code}-{number:03d}",
        point=None,
        fields=present(
            {
                "external_id": cell(row, index["external_id"]),
                "address": cell(row, index["address"]),
                "address_normalized": normalize(cell(row, index["address"])).query,
                "district": cell(row, index["district"]),
                "work_type": work_type,
                "hd_type": hd_type,
                "window_start": window_start,
                "window_end": window_end,
                "skill": norm.skill,
                "priority": norm.priority,
                "priority_tier": norm.priority_tier,
                "normative": norm.name,
                "connection": cell(row, index["connection"]),
                "gigabit": gigabit.casefold() == "да" if gigabit else None,
            }
        ),
    )
    return order, start_date


def parse_datetime(value: str, number: int) -> tuple[str, int]:
    """'17.08.2026 0:01' в ('2026-08-17', 1); иначе отказ с номером строки."""
    found = DATETIME.match(value.strip())
    day, month, year, hours, minutes = (int(part) for part in found.groups()) if found else (0, 0, 0, 0, 0)
    if not found:
        raise ValueError(message(PLUGIN, "import.bad-time", row=number))
    try:
        parsed = datetime(year, month, day, hours, minutes)
    except ValueError as error:
        raise ValueError(message(PLUGIN, "import.bad-time", row=number)) from error
    return parsed.date().isoformat(), hours * 60 + minutes


def with_incident_time(order: Order) -> Order:
    """Авария с окном на сутки получает минуту поступления от 10:00 до 20:00 по хешу id, кратную 5."""
    span = order.fields["window_end"] - order.fields["window_start"]
    if not is_emergency(order) or span < FULL_DAY_WINDOW_MIN:
        return order
    low, high = INCIDENT_HOURS
    digest = hashlib.sha256(f"{INCIDENT_SEED}|{order.id}".encode()).digest()
    reported = low + int.from_bytes(digest[:4], "big") % max(1, high - low)
    reported -= reported % 5
    return replace(order, fields={**order.fields, "window_start": reported, "reported_at": reported})


def with_control(orders: Sequence[Order], name: str, content: bytes) -> tuple[tuple[Order, ...], int]:
    """Статус и бригада из контрольного распределения по строкам с тем же типом работ и началом окна."""
    header, rows = read_rows(name, content)
    control_rows, _ = split_office(rows)
    index = columns(header)
    matched = [
        (order, row)
        for number, (order, row) in enumerate(zip(orders, control_rows, strict=False), start=1)
        if cell(row, index["work_type"]) == order.fields.get("work_type", "")
        and parse_datetime(cell(row, index["start"]), number)[1] == order.fields["window_start"]
    ]
    found = {
        order.id: present(
            {"control_status": cell(row, index["status"]), "control_engineer": cell(row, index["brigade"])}
        )
        for order, row in matched
    }
    return tuple(replace(order, fields={**order.fields, **found.get(order.id, {})}) for order in orders), len(found)


def guess_region(name: str, districts: Sequence[str], known: Mapping[str, ScenarioIn]) -> Region:
    """Участок по имени файла, иначе по районам заявок встроенных сценариев участков."""
    file = compact(name)
    by_name = sorted(REGIONS, key=lambda region: -len(compact(region.id)))
    found = next((region for region in by_name if compact(region.id) in file or compact(region.name) in file), None)
    return found or by_districts(name, districts, known)


def by_districts(name: str, districts: Sequence[str], known: Mapping[str, ScenarioIn]) -> Region:
    """Участок, у встроенного сценария которого больше всего заявок в тех же районах."""
    wanted = {compact(district) for district in districts if district}
    overlaps = [
        (len(wanted & {compact(order.district) for order in known[region.id].orders if order.district}), region)
        for region in REGIONS
        if region.id in known
    ]
    best = max(overlaps, key=lambda pair: pair[0], default=(0, None))
    if best[0] == 0:
        raise ValueError(message(PLUGIN, "import.unknown-region", file=name))
    return best[1]


def compact(text: str) -> str:
    """Только буквы и цифры в нижнем регистре, ё как е."""
    return "".join(char for char in text.casefold().replace("ё", "е") if char.isalnum())
