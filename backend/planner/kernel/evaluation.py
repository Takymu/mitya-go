"""Что дают валидатор и его читатели: нарушения, плановое расписание, объяснения, рекомендации, показатели."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from planner.kernel.messages import Message
from planner.kernel.records import Route


@dataclass(frozen=True)
class Violation:
    """Нарушение с причиной для диспетчера; без заявки и инженера относится ко всему плану."""

    message: Message
    order_id: str | None = None
    engineer_id: str | None = None


@dataclass(frozen=True)
class Explanation:
    """Строка объяснения для карточки заявки, маршрута или плана; topic группирует строки в карточке."""

    message: Message
    order_id: str | None = None
    engineer_id: str | None = None
    topic: str = ""


@dataclass(frozen=True)
class Recommendation:
    """Рекомендация по заявке и команда с аргументами, которой интерфейс её применяет."""

    order_id: str
    message: Message
    command: str = ""
    args: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Metric:
    """Показатель плана: ключ `<plugin-id>.<имя>`, единица (share, min, m, count или пусто) для формата в интерфейсе."""

    key: str
    value: float
    label: Message
    better: Literal["higher", "lower"] | None = None
    unit: str = ""


@dataclass(frozen=True)
class Evaluation:
    """Плановое расписание от evaluate() с нарушениями, показателями и ценой по ярусам из времён валидатора."""

    routes: Mapping[str, Route]
    violations: tuple[Violation, ...] = ()
    unassigned: tuple[str, ...] = ()
    metrics: tuple[Metric, ...] = ()
    cost: Mapping[str, int] = field(default_factory=dict)
