"""Аварийная заявка из события плагина: данные события, их проверка и заявка, как make_urgent_order."""

from __future__ import annotations

import itertools

from pydantic import BaseModel, Field, ValidationError

from planner.kernel import FROZEN
from planner.kernel.api import Moment, View
from planner.kernel.changes import Block
from planner.kernel.messages import message
from planner.kernel.records import Event, Order, Point
from planner.kernel.vocabulary import DAY_MIN, Minute

ID = "emergency-dispatch"
URGENT_ORDER = f"{ID}.urgent-order"


class UrgentOrder(BaseModel):
    """Данные события urgent-order: точка, окно и минуты работ; без order_id id даёт плагин (SOS-NNN)."""

    model_config = FROZEN

    order_id: str | None = Field(default=None, max_length=120, pattern=r"^[^:\s]+$")
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    address: str = Field(default="", max_length=1000)
    district: str = Field(default="", max_length=120)
    skill: str = Field(default="emergency", max_length=120)
    window_start: Minute
    window_end: Minute
    duration_min: int = Field(ge=1, le=DAY_MIN)


def check_event(moment: Moment, view: View) -> Block | None:
    """before:event: событие urgent-order без годных данных, с занятым id или с закрытым окном не принимается."""
    event = moment.event
    if event is None or event.kind != URGENT_ORDER:
        return None
    data = parsed(event)
    if data is None:
        return Block(message(ID, "bad-event"))
    if data.order_id and view.get(Order, data.order_id) is not None:
        return Block(message(ID, "order-exists", order=data.order_id))
    if data.window_end < event.at:
        return Block(message(ID, "window-closed", end=data.window_end, at=event.at))
    return None


def parsed(event: Event) -> UrgentOrder | None:
    """Данные события по модели UrgentOrder; негодные или окно задом наперёд: None."""
    try:
        data = UrgentOrder.model_validate(dict(event.data))
    except ValidationError:
        return None
    return data if data.window_start <= data.window_end else None


def created(event: Event, view: View) -> Order:
    """Аварийная заявка из данных события с полями заявок выгрузки."""
    data = UrgentOrder.model_validate(dict(event.data))
    fields = {
        "address": data.address,
        "district": data.district,
        "skill": data.skill,
        "work_type": "Глобальная проблема",
        "hd_type": "Авария",
        "duration_min": data.duration_min,
        "window_start": data.window_start,
        "window_end": data.window_end,
        "priority": "urgent",
        "geocode_quality": "manual",
        "event_id": event.id,
    }
    return Order(order_id(event, view), Point(data.lat, data.lon, data.address), fields)


def order_id(event: Event, view: View) -> str:
    """Id аварии: заявки, уже созданной событием; свой order_id первого события с ним; иначе SOS-NNN по очереди."""
    orders = tuple(view.all(Order))
    made = {order.fields["event_id"]: order.id for order in orders if "event_id" in order.fields}
    if event.id in made:
        return made[event.id]
    calls = {item.id: item for item in (*view.all(Event), event) if item.kind == URGENT_ORDER}
    asked = {item.id: wanted(item) for item in sorted(calls.values(), key=lambda item: (item.at, item.id))}
    owners = {name: call_id for call_id, name in reversed(asked.items()) if name is not None}
    own = asked[event.id]
    if own is not None and owners[own] == event.id:
        return own
    queue = [call_id for call_id, name in asked.items() if call_id not in made and owners.get(name) != call_id]
    taken = {*(order.id for order in orders), *owners}
    names = (f"SOS-{index:03d}" for index in itertools.count(len(orders) + 1))
    free = (name for name in names if name not in taken)
    return next(itertools.islice(free, queue.index(event.id), None))


def wanted(event: Event) -> str | None:
    """order_id из данных события urgent-order, если он задан."""
    data = parsed(event)
    return data.order_id if data else None
