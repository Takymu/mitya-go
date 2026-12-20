"""Импорт одной смены. Сначала разбираем оба файла целиком, затем меняем данные."""
import csv
import io
import zipfile
from datetime import datetime, time
from pathlib import Path

from openpyxl import Workbook, load_workbook
from pydantic import ValidationError

from planner.paths import DATA_DIR
from .models import Job, Request, Worker

SAMPLES = DATA_DIR / "mityago"
LIMIT = 2_000_000


def cell(value) -> str:
    if isinstance(value, time):
        return value.strftime("%H:%M")
    if isinstance(value, datetime):
        return value.date().isoformat()
    return "" if value is None else str(value).strip()


def rows(name: str, raw: bytes):
    if len(raw) > LIMIT:
        raise ValueError("Размер файла превышает 2 МБ")
    ext = Path(name).suffix.lower()
    if ext == ".csv":
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1251")
        header = text.split("\n", 1)[0]
        delimiter = max((";", ",", "\t"), key=header.count)
        yield from csv.reader(io.StringIO(text), delimiter=delimiter, strict=True)
    elif ext == ".xlsx":
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            if len(archive.infolist()) > 300 or sum(i.file_size for i in archive.infolist()) > 12_000_000:
                raise ValueError("Книга слишком велика")
        book = load_workbook(io.BytesIO(raw), read_only=True, data_only=True, keep_links=False)
        try:
            sheet = book.active
            if (sheet.max_column or 0) > 40 or (sheet.max_row or 0) > 1001:
                raise ValueError("В листе слишком много строк или столбцов")
            yield from sheet.iter_rows(values_only=True)
        finally:
            book.close()
    else:
        raise ValueError("Поддерживаются только .xlsx и .csv")


def parse(name: str, raw: bytes, workers: bool):
    result = {}
    kind = "Мастера" if workers else "Заявки"
    number = 1
    try:
        table = rows(name, raw)
        header = [cell(v).lower() for v in next(table)]
        if "id" not in header or len(set(header)) != len(header):
            raise ValueError("Проверьте заголовки по образцу и столбец id")
        for number, line in enumerate(table, 2):
            if number > 1001:
                raise ValueError("Слишком много строк")
            if not any(cell(v) for v in line):
                continue
            if len(line) > len(header):
                raise ValueError("В строке больше значений, чем столбцов")
            data = {k: cell(v) for k, v in zip(header, line) if k and cell(v)}
            for key in ("lat", "lon"):
                if key not in data:
                    raise ValueError("Уточните координаты адреса (lat, lon)")
                data[key] = data[key].replace(",", ".")
            if workers:
                data["skills"] = data.get("skills", "").split("|")
                data["permits"] = dict(item.split("=", 1) for item in data.get("permits", "").split("|") if item)
                person = Worker.model_validate(data)
            else:
                person = Job(**Request.model_validate(data).model_dump())
            if person.id in result:
                raise ValueError(f"Повтор номера {person.id}")
            result[person.id] = person
            if len(result) > (100 if workers else 300):
                raise ValueError("Лимит одной смены — 100 мастеров и 300 заявок")
        if not result:
            raise ValueError("Нет данных")
        return result
    except ValidationError as exc:
        issue = exc.errors()[0]
        field = ".".join(map(str, issue["loc"])) or "время"
        raise ValueError(f"{kind}, строка {number}. Проверьте поле «{field}»") from exc
    except Exception as exc:
        reason = str(exc) if isinstance(exc, ValueError) else "Проверьте формат и содержимое файла"
        raise ValueError(f"{kind}, строка {number}. {reason}") from exc


def example(kind: str, extension: str) -> bytes:
    raw = (SAMPLES / (kind + ".csv")).read_bytes()
    if extension == "csv":
        return b"\xef\xbb\xbf" + raw
    book = Workbook()
    sheet = book.active
    sheet.title = "Мастера" if kind == "masters" else "Заявки"
    for row in rows("example.csv", raw):
        sheet.append(row)
    for column in sheet.columns:
        sheet.column_dimensions[column[0].column_letter].width = max(len(str(c.value)) for c in column) + 4
    sheet.freeze_panes = "B2"
    buf = io.BytesIO()
    book.save(buf)
    return buf.getvalue()
