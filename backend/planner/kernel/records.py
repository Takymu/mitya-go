"""Записи предметной области: неизменяемые данные по id сущности, времена в минутах от полуночи дня."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Literal

from pydantic import BaseModel, Field

from planner.kernel import FROZEN, KERNEL
from planner.kernel.messages import Message, message
from planner.kernel.settings import VariantParams
from planner.kernel.vocabulary import DAY_MIN, Minute

SCHEMA_VERSION = 1

ORDER_ADDED = "order-added"
ORDER_CANCELLED = "order-cancelled"
ORDER_POSTPONED = "order-postponed"
ENGINEER_UNAVAILABLE = "engineer-unavailable"
ENGINEER_DELAYED = "engineer-delayed"

DEPARTED = "departed"
ARRIVED = "arrived"
STARTED = "started"
FINISHED = "finished"
INTERRUPTED = "interrupted"

Migration = Callable[[dict[str, Any]], dict[str, Any]]


@dataclass(frozen=True)
class Point:
    """Точка на карте."""

    lat: float
    lon: float
    address: str = ""


@dataclass(frozen=True)
class Day:
    """Запуск рабочего дня участка; run_of это прежний запуск той же даты, fields это офис участка и часовой пояс."""

    id: str
    date: str
    title: str = ""
    folder: str | None = None
    fields: Mapping[str, Any] = field(default_factory=dict)
    run_of: str | None = None


@dataclass(frozen=True)
class Order:
    """Заявка; поля входных данных лежат в fields и читаются только плагинами, которые их объявили."""

    id: str
    point: Point | None
    fields: Mapping[str, Any] = field(default_factory=dict)


def is_emergency(order: Order | None) -> bool:
    """Авария по срочному приоритету или первому ярусу заявки."""
    fields = order.fields if order else {}
    return fields.get("priority") == "urgent" or fields.get("priority_tier") in (1, "1")


@dataclass(frozen=True)
class Engineer:
    """Инженер; mode это открытая строка вида транспорта, машина берётся из парка по vehicle_id."""

    id: str
    name: str
    mode: str
    vehicle_id: str | None = None
    fields: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Vehicle:
    """Конкретная машина парка."""

    id: str
    mode: str
    fields: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Plan:
    """Версия плана: порядок, параметры, события, заметки и происхождение расчёта; времена от валидатора."""

    id: str
    day_id: str
    version: int
    routes: Mapping[str, tuple[str, ...]]
    params: VariantParams
    planned_from: int = 0
    basis: int = 0
    parent_id: str | None = None
    group_id: str | None = None
    origin: str = "engine"
    status: str = "draft"
    name: str = ""
    events: tuple[str, ...] = ()
    notes: tuple[Message, ...] = ()
    tiers: tuple[str, ...] = ("main",)
    engine: str = ""
    instance_id: str = ""
    seed: int | None = None
    time_limit_s: int | None = None


@dataclass(frozen=True)
class Visit:
    """Визит одного из двух расписаний: плановый от валидатора или фактический по фактам с поля."""

    order_id: str
    depart: int
    arrive: int
    start: int
    finish: int
    travel_min: int = 0
    travel_m: int = 0
    frozen: bool = False
    finished: bool = False


@dataclass(frozen=True)
class Route:
    """Маршрут инженера в одном расписании, ключ это engineer_id."""

    engineer_id: str
    visits: tuple[Visit, ...] = ()
    end: int = 0
    break_span: tuple[int, int] | None = None
    distance_m: int = 0
    travel_min: int = 0
    work_min: int = 0
    wait_min: int = 0


@dataclass(frozen=True)
class Event:
    """Событие дня в минуту дня: вид базы или `<plugin-id>.<вид>`; data вида базы проверяет EVENT_DATA."""

    id: str
    at: int
    kind: str
    data: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not 0 <= self.at < DAY_MIN:
            raise ValueError(message(KERNEL, "event.at", at=self.at))


class OrderEventData(BaseModel):
    """Данные order-added и order-cancelled."""

    model_config = FROZEN

    order_id: str = Field(min_length=1)


class OrderPostponedData(BaseModel):
    """Данные order-postponed: заявка ждёт до минуты until."""

    model_config = FROZEN

    order_id: str = Field(min_length=1)
    until: Minute


class EngineerEventData(BaseModel):
    """Данные engineer-unavailable."""

    model_config = FROZEN

    engineer_id: str = Field(min_length=1)


class EngineerDelayedData(BaseModel):
    """Данные engineer-delayed: инженер свободен на minutes позже."""

    model_config = FROZEN

    engineer_id: str = Field(min_length=1)
    minutes: int = Field(ge=0, le=DAY_MIN)


@dataclass(frozen=True)
class PositionFact:
    """Отметка положения; carrier это person или car, source это источник; части id без ":"."""

    engineer_id: str
    at_s: int
    point: Point
    carrier: str = "person"
    source: str = ""
    accuracy_m: float | None = None
    speed_kmh: float | None = None

    def __post_init__(self) -> None:
        _check_id_parts(self.engineer_id, self.carrier)

    @property
    def id(self) -> str:
        """Детерминированный id `<engineer_id>:<carrier>:<at_s>`: повтор факта безопасен."""
        return f"{self.engineer_id}:{self.carrier}:{self.at_s}"


@dataclass(frozen=True)
class StatusFact:
    """Статус визита (departed, arrived, started, finished, interrupted); части id без ":"."""

    engineer_id: str
    order_id: str
    status: str
    at_s: int
    source: str = ""

    def __post_init__(self) -> None:
        _check_id_parts(self.engineer_id, self.order_id, self.status)

    @property
    def id(self) -> str:
        """Детерминированный id `<engineer_id>:<order_id>:<status>:<at_s>`: повтор безопасен, попытки различны."""
        return f"{self.engineer_id}:{self.order_id}:{self.status}:{self.at_s}"


@dataclass(frozen=True)
class EngineerState:
    """Инженер в момент дня: замороженные визиты и откуда продолжать; position None значит ещё не выехал."""

    engineer_id: str
    free_at: int
    position: Point | None = None
    done: tuple[Visit, ...] = ()
    closed: bool = False
    break_span: tuple[int, int] | None = None
    load_min: int = 0
    distance_m: int = 0

    def __post_init__(self) -> None:
        """Начатый перерыв заканчивается до следующего выезда или работы инженера."""
        if self.break_span is not None and self.free_at < self.break_span[1]:
            object.__setattr__(self, "free_at", self.break_span[1])


@dataclass(frozen=True)
class DayState:
    """Состояние дня в секунду at_s (at это её минута), выведенное из журнала дня до записи basis."""

    day_id: str
    at: int
    basis: int
    pool: tuple[str, ...]
    engineers: Mapping[str, EngineerState]
    at_s: int


@dataclass(frozen=True)
class RecordType:
    """Тип записи плагина; global живёт вне дней, plan_fact сохраняет конфликты маршрута и участвует в отмене плана."""

    kind: str
    cls: type
    version: int = 1
    migrations: Mapping[int, Migration] = field(default_factory=dict)
    scope: Literal["day", "global"] = "day"
    plan_fact: bool = False
    planning_input: bool = True


EVENT_DATA: Mapping[str, type[BaseModel]] = MappingProxyType({
    ORDER_ADDED: OrderEventData,
    ORDER_CANCELLED: OrderEventData,
    ORDER_POSTPONED: OrderPostponedData,
    ENGINEER_UNAVAILABLE: EngineerEventData,
    ENGINEER_DELAYED: EngineerDelayedData,
})

RECORD_KINDS: Mapping[str, type] = MappingProxyType({
    "day": Day,
    "order": Order,
    "engineer": Engineer,
    "vehicle": Vehicle,
    "plan": Plan,
    "event": Event,
    "fact.position": PositionFact,
    "fact.status": StatusFact,
})


def _check_id_parts(*parts: str) -> None:
    for part in parts:
        if ":" in part:
            raise ValueError(message(KERNEL, "fact.id", part=part))
