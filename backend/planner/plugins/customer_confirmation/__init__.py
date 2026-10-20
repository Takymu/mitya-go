"""Подтверждённое клиентом время сужает официальное окно заявки."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from planner.kernel import FROZEN
from planner.kernel.api import Nodes, PluginApi, View
from planner.kernel.changes import Actor, Block, Change, Delete, Put
from planner.kernel.evaluation import Evaluation, Explanation
from planner.kernel.manifest import Manifest
from planner.kernel.messages import message
from planner.kernel.records import Order, RecordType
from planner.kernel.terms import OrderWindow
from planner.kernel.vocabulary import DAY_MIN

ID = "customer-confirmation"


class Settings(BaseModel):
    """Допуск до и после подтверждённого времени в минутах."""

    model_config = FROZEN

    before_min: int = Field(default=30, ge=0, strict=True)
    after_min: int = Field(default=30, ge=0, strict=True)


@dataclass(frozen=True)
class Confirmation:
    """Подтверждение заявки дня: время приезда, действующее лицо и время записи базы."""

    id: str
    at_min: int
    confirmed_by: Actor
    confirmed_at: str


class OrderArgs(BaseModel):
    """Заявка подтверждения."""

    model_config = FROZEN

    order_id: str = Field(min_length=1)


class ConfirmArgs(BaseModel):
    """Заявка и подтверждённая минута дня."""

    model_config = FROZEN

    order_id: str = Field(min_length=1)
    at_min: int = Field(ge=0, lt=DAY_MIN, strict=True)


MANIFEST = Manifest(
    id=ID,
    version="1.0.0",
    contract="1.1",
    provides=("customer-confirmation",),
    uses=("order-window",),
    settings=Settings.model_json_schema(),
    fields={"order": {"window_start": {"type": "integer"}, "window_end": {"type": "integer"}}},
    i18n=ID,
)


def register(api: PluginApi) -> None:
    """Запись дня, команды, жёсткое окно и строки карточки диспетчера."""
    api.add("records", RecordType("customer-confirmation.confirmed", Confirmation, plan_fact=True))
    api.add("commands", confirm, "confirm")
    api.add("commands", cancel, "cancel")
    api.add("constraints", constraints)
    api.add("explanations", explain)


def confirm(args: Mapping[str, Any], view: View) -> Sequence[Change] | Block:
    """Сохраняет подтверждение, даже если текущий маршрут нарушает новое окно."""
    try:
        parsed = ConfirmArgs.model_validate(args)
    except ValidationError:
        return Block(message(ID, "args.confirm"))
    order = view.get(Order, parsed.order_id)
    if order is None:
        return Block(message(ID, "order.unknown", order=parsed.order_id))
    window = window_of(order)
    if window is None:
        return Block(message(ID, "window.missing", order=parsed.order_id))
    if not window[0] <= parsed.at_min <= window[1]:
        return Block(message(ID, "outside-window", order=parsed.order_id, start=window[0], end=window[1]))

    return [Put(Confirmation(parsed.order_id, parsed.at_min, view.actor, view.now))]


def cancel(args: Mapping[str, Any], view: View) -> Sequence[Change] | Block:
    """Снимает подтверждение заявки дня; повтор ничего не меняет."""
    try:
        parsed = OrderArgs.model_validate(args)
    except ValidationError:
        return Block(message(ID, "args.cancel"))
    if view.get(Order, parsed.order_id) is None:
        return Block(message(ID, "order.unknown", order=parsed.order_id))
    if view.get(Confirmation, parsed.order_id) is None:
        return []

    return [Delete(Confirmation, parsed.order_id)]


def constraints(view: View, nodes: Nodes) -> Iterator[OrderWindow]:
    """Подтверждённое окно всегда пересекается с официальным, в том числе при переносах."""
    for order_id in nodes.order_node:
        found = view.get(Confirmation, order_id)
        window = confirmed_window(found, view) if found else None
        if window is not None:
            yield OrderWindow(order_id, *window)


def explain(evaluation: Evaluation, view: View) -> Iterator[Explanation]:
    """Подтверждение и конфликт с текущим маршрутом в карточке заявки."""
    for found in view.all(Confirmation):
        window = confirmed_window(found, view)
        if window is None:
            continue
        yield Explanation(
            message(ID, "confirmed", at=found.at_min, start=window[0], end=window[1]),
            order_id=found.id,
            topic=ID,
        )
        for engineer_id, route in evaluation.routes.items():
            for visit in route.visits:
                if visit.order_id == found.id and not window[0] <= visit.start <= window[1]:
                    yield Explanation(
                        message(ID, "violated", start=window[0], end=window[1], begin=visit.start),
                        order_id=found.id,
                        engineer_id=engineer_id,
                        topic=ID,
                    )


def confirmed_window(found: Confirmation, view: View) -> tuple[int, int] | None:
    """Окно подтверждения внутри официального окна заявки."""
    window = window_of(view.get(Order, found.id))
    if window is None:
        return None
    settings = Settings.model_validate(view.settings)
    return max(window[0], found.at_min - settings.before_min), min(window[1], found.at_min + settings.after_min)


def window_of(order: Order | None) -> tuple[int, int] | None:
    """Официальное окно начала работы по полям заявки."""
    fields = order.fields if order else {}
    start, end = fields.get("window_start"), fields.get("window_end")
    if start is None or end is None:
        return None
    return int(start), int(end)
