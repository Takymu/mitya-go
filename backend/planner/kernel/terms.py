"""Вклады плагинов в словарь: ограничения по правилу collect и слагаемые цели по правилу sum."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from planner.kernel.vocabulary import Matrix


@dataclass(frozen=True)
class OrderWindow:
    """О1 order-window: окно начала работы по заявке (не прибытия); окна разных плагинов пересекаются."""

    order_id: str
    start: int
    end: int


@dataclass(frozen=True)
class RouteWindow:
    """О1 route-window: выезд не раньше start, последняя работа кончается до end; окна пересекаются."""

    engineer_id: str
    start: int
    end: int


@dataclass(frozen=True)
class Allowed:
    """О2 allowed: кто может обслуживать заявку; множества пересекаются."""

    order_id: str
    engineer_ids: frozenset[str]


@dataclass(frozen=True)
class ExtraService:
    """О3 extra-service: добавочные минуты обслуживания пары; складываются."""

    engineer_id: str
    order_id: str
    minutes: int


@dataclass(frozen=True)
class ForbiddenPair:
    """О4 forbidden-pairs: две заявки не стоят в одном маршруте; пары объединяются."""

    first: str
    second: str


@dataclass(frozen=True)
class Demand:
    """О5 capacity: потребность незамороженного визита заявки по виду; складывается."""

    order_id: str
    kind: str
    amount: int


@dataclass(frozen=True)
class Capacity:
    """О5 capacity: остаток вместимости маршрута по виду на минуту дня; берётся меньший."""

    engineer_id: str
    kind: str
    amount: int


@dataclass(frozen=True)
class Range:
    """О5 range: запас хода маршрута в метрах; берётся меньший."""

    engineer_id: str
    max_m: int


@dataclass(frozen=True)
class SyncVisit:
    """sync-visit: заявке нужны два инженера сразу, начала визитов расходятся не больше max_gap_min; берётся меньший."""

    order_id: str
    max_gap_min: int = 0


@dataclass(frozen=True)
class Break:
    """Добавление 1 break: перерыв инженера вне работы; окна начала пересекаются, длительность наибольшая."""

    engineer_id: str
    earliest: int
    latest: int
    minutes: int


@dataclass(frozen=True)
class FirstVisit:
    """Добавление 4 first-visit: первый незамороженный визит маршрута; разные ответы это конфликт с причиной."""

    engineer_id: str
    order_id: str


@dataclass(frozen=True)
class DropPrice:
    """Ц1 drop-price: цена непостановки заявки в ярусе; складывается по ярусу."""

    order_id: str
    tier: str
    amount: int


@dataclass(frozen=True)
class PairPrice:
    """Ц2 pair-price: цена пары инженер-заявка в ярусе; складывается по ярусу."""

    engineer_id: str
    order_id: str
    tier: str
    amount: int


@dataclass(frozen=True)
class LegPrice:
    """Ц3 leg-price, с видом транспорта leg-price-by-mode: матрица цены отрезка по узлам сборки."""

    tier: str
    matrix: Matrix
    mode: str | None = None


@dataclass(frozen=True)
class DistancePrice:
    """Ц3 distance-price: цена метра пробега маршрута по матрице его вида транспорта; складывается по ярусу."""

    tier: str
    per_m: int


@dataclass(frozen=True)
class FixedPrice:
    """Ц4 fixed-price: цена использования инженера; складывается по ярусу."""

    engineer_id: str
    tier: str
    amount: int


@dataclass(frozen=True)
class MinutePrice:
    """Ц5 minute-price: цена минуты маршрута от выезда до конца последней работы, с ожиданием; сумма по ярусу."""

    engineer_id: str
    tier: str
    amount: int


@dataclass(frozen=True)
class SoftStart:
    """Ц6 soft-start-lower или soft-start-upper: мягкая граница начала работ; сводится merge_soft_bounds."""

    order_id: str
    side: Literal["lower", "upper"]
    at: int
    tier: str
    per_min: int


@dataclass(frozen=True)
class SoftEnd:
    """Ц6 soft-route-end: мягкая граница конца маршрута; сводится merge_soft_bounds как верхняя."""

    engineer_id: str
    at: int
    tier: str
    per_min: int


@dataclass(frozen=True)
class LoadSpread:
    """Добавление 2 load-spread: цена минуты разброса: наибольшая загрузка минус наименьшая начальная загрузка."""

    tier: str
    per_min: int


@dataclass(frozen=True)
class ZoneReturn:
    """Добавление 3 zone-return: цена возврата в покинутую зону и зона каждого узла; действует первый вклад."""

    zone_of_node: tuple[int, ...]
    tier: str
    amount: int


Constraint = (
    OrderWindow | RouteWindow | Allowed | ExtraService | ForbiddenPair | Demand | Capacity | Range | SyncVisit | Break
    | FirstVisit
)
Objective = (
    DropPrice | PairPrice | LegPrice | DistancePrice | FixedPrice | MinutePrice | SoftStart | SoftEnd | LoadSpread
    | ZoneReturn
)
