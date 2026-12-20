"""Повтор записанного дня: факты с поля строками JSONL в день вида и выгрузка фактов дня в тот же формат."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Annotated, Literal

from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from planner.kernel import FROZEN
from planner.kernel.api import Export, View
from planner.kernel.changes import Block, Change, Put
from planner.kernel.messages import message
from planner.kernel.records import Engineer, Order, Point, PositionFact, StatusFact
from planner.plugins.field_sim.simulator import DAY_S, PLUGIN, Fact

MAX_MB = 64
MAX_BYTES = MAX_MB * 1024 * 1024
SOURCE = f"{PLUGIN}.jsonl"

Id = Annotated[str, Field(min_length=1, pattern=r"^[^:]+$")]
Second = Annotated[int, Field(ge=0, lt=DAY_S)]


class PositionLine(BaseModel):
    """Строка отметки положения: человек, машина или точка аварийного выезда."""

    model_config = FROZEN

    type: Literal["position"] = "position"
    engineer_id: Id
    at_s: Second
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    carrier: Literal["person", "car", "emergency-dispatch"] = "person"
    source: str = ""


class StatusLine(BaseModel):
    """Строка статуса визита."""

    model_config = FROZEN

    type: Literal["status"] = "status"
    engineer_id: Id
    order_id: Id
    status: Literal["departed", "arrived", "started", "finished", "interrupted"]
    at_s: Second
    source: str = ""


LINE = TypeAdapter(Annotated[PositionLine | StatusLine, Field(discriminator="type")])


def replay(files: Mapping[str, bytes], view: View) -> Sequence[Change] | Block:
    """Новые факты из файлов JSONL в день вида; большой файл, плохая строка, инженер или заявка не из дня: блок."""
    changes: list[Change] = []
    for name, content in files.items():
        if len(content) > MAX_BYTES:
            return Block(message(PLUGIN, "replay.too-large", file=name, max_mb=MAX_MB))
        for number, line in enumerate(content.splitlines(), 1):
            if not line.strip():
                continue
            try:
                parsed = LINE.validate_json(line)
            except ValidationError:
                return Block(message(PLUGIN, "replay.bad-line", file=name, line=number))
            if not known(parsed, view):
                return Block(message(PLUGIN, "replay.unknown", file=name, line=number))
            fact = fact_of(parsed)
            if view.get(type(fact), fact.id) is None:
                changes.append(Put(fact))
    return changes


def known(line: PositionLine | StatusLine, view: View) -> bool:
    """Инженер строки и заявка статуса есть в дне вида."""
    if view.get(Engineer, line.engineer_id) is None:
        return False
    return not isinstance(line, StatusLine) or view.get(Order, line.order_id) is not None


def record(view: View) -> Export:
    """Факты дня вида по времени строками JSONL для повтора."""
    facts = sorted([*view.all(StatusFact), *view.all(PositionFact)], key=lambda fact: fact.at_s)
    content = "".join(line_of(fact).model_dump_json() + "\n" for fact in facts)
    return Export(f"{view.day.day_id}-field.jsonl", "application/x-ndjson", content.encode("utf-8"))


def fact_of(line: PositionLine | StatusLine) -> Fact:
    """Факт базы из строки; без источника в строке источник это повтор."""
    source = line.source or SOURCE
    if isinstance(line, StatusLine):
        return StatusFact(line.engineer_id, line.order_id, line.status, line.at_s, source)
    return PositionFact(line.engineer_id, line.at_s, Point(line.lat, line.lon), line.carrier, source)


def line_of(fact: Fact) -> PositionLine | StatusLine:
    """Строка из факта базы."""
    if isinstance(fact, StatusFact):
        return StatusLine(
            engineer_id=fact.engineer_id, order_id=fact.order_id, status=fact.status, at_s=fact.at_s, source=fact.source
        )
    return PositionLine(
        engineer_id=fact.engineer_id,
        at_s=fact.at_s,
        lat=fact.point.lat,
        lon=fact.point.lon,
        carrier=fact.carrier,
        source=fact.source,
    )
