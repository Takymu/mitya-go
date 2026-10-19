"""Записи плагина при дне: откуда взяты данные дня и заготовки событий демо."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from planner.kernel.records import Order


@dataclass(frozen=True)
class DaySource:
    """Откуда взят день id: импорт, файл, дата выгрузки, участок справочника, штат, seed, совпавший контроль."""

    id: str
    source: str
    file: str
    date: str
    region: str
    workforce: str = ""
    generator_seed: int | None = None
    control_matched: int | None = None


@dataclass(frozen=True)
class Preset:
    """Заготовка события демо: минута, вид события базы, его данные и новая заявка для order-added."""

    at: int
    kind: str
    data: Mapping[str, Any] = field(default_factory=dict)
    order: Order | None = None


@dataclass(frozen=True)
class DayPresets:
    """Заготовки событий дня id по порядку файла."""

    id: str
    presets: tuple[Preset, ...] = ()
