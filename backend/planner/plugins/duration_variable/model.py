"""Коэффициент сложности k по характеристикам дома: ручные, из полей импорта или синтетические по устойчивому seed."""

from __future__ import annotations

import hashlib
import math
import random
import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import reduce
from operator import add
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from planner.kernel import FROZEN
from planner.kernel.messages import Message, message
from planner.kernel.records import Order

PLUGIN = "duration-variable"
CONNECTION = "connection"
EMERGENCY = "emergency"
HOUSE = ("floor", "elevator", "entrances", "apartments", "wiring")

Source = Literal["manual", "import", "synthetic", "none"]

Delta = Annotated[float, Field(ge=-1.0, le=5.0)]


class Settings(BaseModel):
    """Синтетические дома по seed варианта и поправки к k (доли); k ограничен снизу и сверху."""

    model_config = FROZEN

    synthesize: bool = True
    minimum_factor: float = Field(default=0.7, gt=0.0, le=1.0)
    maximum_factor: float = Field(default=2.0, ge=1.0, le=5.0)
    no_lift_medium: Delta = 0.20
    no_lift_high: Delta = 0.35
    wiring_ready: Delta = -0.20
    wiring_complex: Delta = 0.20
    gigabit: Delta = 0.10


@dataclass(frozen=True)
class Factors:
    """Ручные характеристики дома у заявки, id это id заявки; синтетические не хранятся, их даёт seed."""

    __pydantic_config__ = ConfigDict(extra="forbid")

    id: str
    floor: Annotated[int, Field(ge=1, le=120)] | None = None
    elevator: bool | None = None
    entrances: Annotated[int, Field(ge=1, le=100)] | None = None
    apartments: Annotated[int, Field(ge=1, le=10000)] | None = None
    wiring: Literal["ready", "normal", "complex"] = "normal"
    gigabit: bool | None = None


FACTORS = TypeAdapter(Factors)


def stable_seed(value: str, seed: int) -> int:
    """Seed из строки и общего seed, одинаковый между запусками."""
    return int.from_bytes(hashlib.sha256(f"{seed}|{value}".encode()).digest()[:8], "big")


def synthetic(order: Order, seed: int) -> Factors:
    """Дом по адресу и квартира по заявке из устойчивого seed; гигабит из данных заявки."""
    address = text(order, "address_normalized") or text(order, "address")
    house = re.sub(r"\s+", " ", address).strip().casefold()
    building = random.Random(stable_seed(house, seed))
    task = random.Random(stable_seed(f"{house}|{order.id}", seed))
    floors = building.choice([5, 9, 12, 16, 20])
    entrances = building.randint(1, 6)
    floor = task.randint(1, floors)
    elevator = floors >= 9 or building.random() > 0.70
    apartments = floors * entrances * building.choice([3, 4, 6])
    wiring = task.choices(["ready", "normal", "complex"], [0.25, 0.50, 0.25])[0]
    gigabit = order.fields.get("gigabit")
    return Factors(order.id, floor, elevator, entrances, apartments, wiring, gigabit if isinstance(gigabit, bool) else None)


def imported(order: Order) -> Factors | None:
    """Характеристики дома из полей заявки, если импорт дал хоть одну годную; значение вне пределов считается пустым."""
    given = {name: order.fields[name] for name in HOUSE if valid(order.id, name, order.fields.get(name))}
    if not given:
        return None
    gigabit = order.fields.get("gigabit")
    return FACTORS.validate_python({**given, "id": order.id, "gigabit": gigabit if isinstance(gigabit, bool) else None})


def valid(order_id: str, name: str, value: Any) -> bool:
    """Значение характеристики дома задано и в пределах Factors."""
    if value is None:
        return False
    try:
        FACTORS.validate_python({"id": order_id, name: value})
    except ValidationError:
        return False
    return True


def text(order: Order, name: str) -> str:
    """Текстовое поле заявки; значение другого типа считается пустым."""
    value = order.fields.get(name)
    return value if isinstance(value, str) else ""


def adjustments(order: Order, factors: Factors, settings: Settings) -> tuple[tuple[float, Message], ...]:
    """Поправки к k с их строками для диспетчера по порядку правил."""
    skill = order.fields.get("skill")
    found = []
    if factors.elevator is False and factors.floor and factors.floor >= 5:
        delta = settings.no_lift_high if factors.floor >= 10 else settings.no_lift_medium
        found.append((delta, message(PLUGIN, "no-lift", floor=factors.floor, percent=percent(delta))))
    if skill == CONNECTION and factors.wiring != "normal":
        delta = settings.wiring_ready if factors.wiring == "ready" else settings.wiring_complex
        found.append((delta, message(PLUGIN, f"wiring-{factors.wiring}", percent=percent(delta))))
    if skill == EMERGENCY:
        delta = min(0.25, 0.03 * max(0, (factors.entrances or 1) - 1) + 0.001 * max(0, (factors.apartments or 40) - 40))
        if delta:
            found.append((delta, message(PLUGIN, "network-scale", percent=percent(delta))))
    if skill == CONNECTION and factors.gigabit is True:
        found.append((settings.gigabit, message(PLUGIN, "gigabit", percent=percent(settings.gigabit))))
    return tuple(found)


def coefficient(order: Order, factors: Factors | None, settings: Settings) -> tuple[float, tuple[Message, ...]]:
    """k как 1 плюс поправки по порядку, в пределах настроек, до 4 знаков; и строки поправок, без данных строка о том."""
    found = adjustments(order, factors, settings) if factors else ()
    total = reduce(add, (delta for delta, _ in found), 1.0)
    k = round(max(settings.minimum_factor, min(settings.maximum_factor, total)), 4)
    return k, tuple(line for _, line in found) if factors else (message(PLUGIN, "no-data"),)


def minutes(split: Mapping[str, Any], k: float) -> int:
    """Работы по нормативу, умноженные на k, плюс документы без коэффициента, вверх до минуты."""
    return math.ceil(round(split["tech_min"] * k, 8) + split["docs_min"])


def percent(delta: float) -> int:
    """Доля как целые проценты."""
    return round(delta * 100)
