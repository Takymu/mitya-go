"""Сценарий JSON первого этапа (data/scenarios): модели файла и перевод в записи дня, перенос core/models.Scenario."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import date as calendar_date, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from planner.kernel.records import (
    ENGINEER_DELAYED,
    ENGINEER_UNAVAILABLE,
    ORDER_ADDED,
    ORDER_CANCELLED,
    Engineer,
    Order,
    Point,
    is_emergency,
)
from planner.kernel.vocabulary import DAY_MIN
from planner.plugins.data_beeline.records import Preset

INPUT = ConfigDict(frozen=True)
HHMM = Annotated[str, Field(pattern=r"^(([01]?\d|2[0-3]):[0-5]\d|24:00)$")]
Moment = Annotated[str, Field(pattern=r"^([01]?\d|2[0-3]):[0-5]\d$")]
Lat = Annotated[float, Field(ge=-90, le=90, allow_inf_nan=False)]
Lon = Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)]
Skill = Literal["local", "connection", "emergency"]
Mode = Literal["car", "foot", "bike", "public"]
StartMode = Literal["office", "home", "base"]


class PlaceIn(BaseModel):
    """Точка файла: адрес и координаты, если они есть."""

    model_config = INPUT

    address: str
    lat: Lat | None = None
    lon: Lon | None = None


class AttributesIn(BaseModel):
    """Атрибуты заявки из выгрузки, которые идут в поля заявки; остальные пропускаются."""

    model_config = INPUT

    normative: str | None = None
    connection: str | None = None
    gigabit: bool | None = None
    reported_at: Moment | None = None
    reported_live: bool | None = None
    control_status: str | None = None
    control_engineer: str | None = None
    floor: int | None = Field(default=None, ge=1, le=120)
    elevator: bool | None = None
    entrances: int | None = Field(default=None, ge=1, le=100)
    apartments: int | None = Field(default=None, ge=1, le=10000)
    wiring: Literal["ready", "normal", "complex"] | None = None


class OrderIn(BaseModel):
    """Заявка файла."""

    model_config = INPUT

    id: str = Field(min_length=1)
    external_id: str = ""
    address: str
    address_normalized: str = ""
    district: str = ""
    lat: Lat | None = None
    lon: Lon | None = None
    geocode_quality: Literal["exact", "street", "district", "manual", "none"] = "none"
    skill: Skill
    work_type: str = ""
    description: str = ""
    duration_min: int = Field(gt=0, le=DAY_MIN)
    window_start: Moment
    window_end: HHMM
    priority: Literal["normal", "urgent"] = "normal"
    priority_tier: int = Field(default=3, ge=1, le=3)
    required_transport: Mode | None = None
    attributes: AttributesIn = AttributesIn()

    @model_validator(mode="after")
    def _window_in_order(self) -> OrderIn:
        if minutes(self.window_start) > minutes(self.window_end):
            raise ValueError("window_start after window_end")
        return self


class EngineerIn(BaseModel):
    """Инженер файла."""

    model_config = INPUT

    id: str = Field(min_length=1)
    name: str
    skills: list[Skill] = Field(min_length=1, max_length=3)
    transport: Mode
    shift_start: Moment
    shift_end: HHMM
    start: PlaceIn
    home: PlaceIn | None = None
    workforce_id: str = ""
    start_modes: list[StartMode] | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def _shift_in_order(self) -> EngineerIn:
        if minutes(self.shift_start) > minutes(self.shift_end):
            raise ValueError("shift_start after shift_end")
        return self


class OrderEventIn(BaseModel):
    """Заготовка новой или аварийной заявки."""

    model_config = INPUT

    type: Literal["urgent_order", "new_order"]
    time: Moment
    order: OrderIn


class CancelEventIn(BaseModel):
    """Заготовка отмены заявки."""

    model_config = INPUT

    type: Literal["cancel_order"]
    time: Moment
    order_id: str = Field(min_length=1)


class EngineerEventIn(BaseModel):
    """Заготовка выбытия или задержки инженера."""

    model_config = INPUT

    type: Literal["engineer_unavailable", "engineer_delayed"]
    time: Moment
    engineer_id: str = Field(min_length=1)
    minutes: int = Field(default=0, ge=0, le=1440)


class MetaIn(BaseModel):
    """Сведения о сборке файла: seed синтетического состава."""

    model_config = INPUT

    generator_seed: int | None = None


class ScenarioIn(BaseModel):
    """Сценарий одного дня участка."""

    model_config = INPUT

    id: str
    name: str
    date: str
    office: PlaceIn
    orders: list[OrderIn] = []
    engineers: list[EngineerIn] = []
    events: list[Annotated[OrderEventIn | CancelEventIn | EngineerEventIn, Field(discriminator="type")]] = []
    meta: MetaIn = MetaIn()

    @field_validator("date")
    @classmethod
    def _calendar_date(cls, value: str) -> str:
        if "." in value:
            return datetime.strptime(value, "%d.%m.%Y").date().isoformat()
        return calendar_date.fromisoformat(value).isoformat()


def order_record(order: OrderIn) -> Order:
    """Заявка базы с полями выгрузки; окна в минутах дня."""
    extra = order.attributes
    located = order.lat is not None and order.lon is not None
    return Order(
        id=order.id,
        point=Point(order.lat, order.lon, order.address) if located else None,
        fields=present(
            {
                "external_id": order.external_id,
                "address": order.address,
                "address_normalized": order.address_normalized,
                "district": order.district,
                "work_type": order.work_type,
                "hd_type": order.description,
                "window_start": minutes(order.window_start),
                "window_end": minutes(order.window_end),
                "skill": order.skill,
                "priority": order.priority,
                "priority_tier": order.priority_tier,
                "normative": extra.normative,
                "duration_min": order.duration_min,
                "required_mode": order.required_transport,
                "geocode_quality": order.geocode_quality,
                "connection": extra.connection,
                "gigabit": extra.gigabit,
                "reported_at": minutes(extra.reported_at) if extra.reported_at else None,
                "reported_live": extra.reported_live,
                "control_status": extra.control_status,
                "control_engineer": extra.control_engineer,
                "floor": extra.floor,
                "elevator": extra.elevator,
                "entrances": extra.entrances,
                "apartments": extra.apartments,
                "wiring": extra.wiring,
            }
        ),
    )


def engineer_record(engineer: EngineerIn) -> Engineer:
    """Инженер базы: вид транспорта в mode, навыки, смена в минутах дня, точка выезда и дом."""
    return Engineer(
        id=engineer.id,
        name=engineer.name,
        mode=engineer.transport,
        fields=present(
            {
                "skills": list(engineer.skills),
                "shift_start": minutes(engineer.shift_start),
                "shift_end": minutes(engineer.shift_end),
                "start": place(engineer.start),
                "home": place(engineer.home) if engineer.home else None,
                "workforce_id": engineer.workforce_id,
                "start_modes": engineer.start_modes,
            }
        ),
    )


def preset(event: OrderEventIn | CancelEventIn | EngineerEventIn) -> Preset:
    """Заготовка события файла как событие базы."""
    at = minutes(event.time)
    if isinstance(event, OrderEventIn):
        order = order_record(event.order)
        urgent = event.type == "urgent_order" or is_emergency(order)
        return Preset(at, ORDER_ADDED, {"order_id": order.id}, reported_live(order, at) if urgent else order)
    if isinstance(event, CancelEventIn):
        return Preset(at, ORDER_CANCELLED, {"order_id": event.order_id})
    if event.type == "engineer_delayed":
        return Preset(at, ENGINEER_DELAYED, {"engineer_id": event.engineer_id, "minutes": event.minutes})
    return Preset(at, ENGINEER_UNAVAILABLE, {"engineer_id": event.engineer_id})


def reported_live(order: Order, at: int) -> Order:
    """Срочная заявка события, как в core/replan.py: приоритет urgent, поступление в минуту события, если не задано."""
    reported = order.fields.get("reported_at", at)
    return replace(order, fields={**order.fields, "priority": "urgent", "reported_at": reported, "reported_live": True})


def place(point: PlaceIn) -> dict[str, Any]:
    """Поле точки {lat, lon, address}."""
    return {"lat": point.lat, "lon": point.lon, "address": point.address}


def present(values: Mapping[str, Any]) -> dict[str, Any]:
    """Поля без пустых значений: None и пустая строка в запись не идут."""
    return {name: value for name, value in values.items() if value is not None and value != ""}


def minutes(hhmm: str) -> int:
    """Минута дня из HH:MM."""
    hours, mins = hhmm.split(":")
    return int(hours) * 60 + int(mins)
