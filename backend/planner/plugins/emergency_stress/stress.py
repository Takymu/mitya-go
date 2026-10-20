"""Стресс-проверка плана авариями: одна авария в точке и минуте дня, пересчёт копии и запись отчёта."""

from __future__ import annotations

import threading
from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

from planner.kernel import FROZEN
from planner.kernel.api import Outcome, View
from planner.kernel.changes import Block, Change, Put
from planner.kernel.messages import message
from planner.kernel.records import ORDER_ADDED, Engineer, Event, Order, Plan
from planner.kernel.vocabulary import DAY_MIN
from planner.plugins.emergency_stress.report import Cell, Report, sorted_cells

ID = "emergency-stress"
DEFAULT_MOMENTS = (630, 750, 870, 990, 1110, 1170)
MAX_RUN_S = 600
SELECTED = "selected"
COPIED_FIELDS = ("work_type", "hd_type")
RUNNING = threading.Lock()


class Settings(BaseModel):
    """Число адресов, минуты аварий, длительность работ, навык и секунды на один пересчёт."""

    model_config = FROZEN

    addresses: int = Field(default=10, ge=1, le=50)
    moments: tuple[int, ...] = Field(default=DEFAULT_MOMENTS, min_length=1, max_length=24)
    duration_min: int = Field(default=60, ge=1, le=DAY_MIN)
    skill: str = Field(default="emergency", min_length=1, max_length=120)
    budget_s: int = Field(default=5, ge=1, le=60)

    @field_validator("moments")
    @classmethod
    def _within_day(cls, value: tuple[int, ...]) -> tuple[int, ...]:
        if any(not 0 <= moment < DAY_MIN for moment in value):
            raise ValueError("moments must be within the day")
        return tuple(sorted(set(value)))

    @model_validator(mode="after")
    def _within_compute_cap(self) -> Settings:
        if self.addresses * len(self.moments) * self.budget_s > MAX_RUN_S:
            raise ValueError(f"addresses x moments x budget_s must be at most {MAX_RUN_S} s")
        return self


def stress(args: Mapping[str, Any], view: View) -> Sequence[Change] | Block:
    """Операция run по выбранному плану, одна за раз: пары момент и адрес, пересчёт копии дня, отчёт в конце."""
    if view.plan is None:
        return Block(message(ID, "no-plan"))
    if view.plan.status != SELECTED:
        return Block(message(ID, "not-selected"))
    settings = settings_of(view, args)
    if not RUNNING.acquire(blocking=False):
        return Block(message(ID, "busy"))
    try:
        return checked(view, view.plan, settings)
    finally:
        RUNNING.release()


def checked(view: View, plan: Plan, settings: Settings) -> Sequence[Change]:
    """Пары момент и адрес по очереди с ходом после каждой; отмена между парами ничего не пишет."""
    points = addresses(view, settings.addresses)
    pairs = [(moment, order) for moment in moments(view, settings) for order in points]
    cells: list[Cell] = []
    for index, (moment, order) in enumerate(pairs, start=1):
        if view.cancel.is_set():
            return []
        cells.append(cell(view, plan, moment, order, settings))
        view.report(index / len(pairs))
    if view.cancel.is_set():
        return []
    return [Put(report_of(plan, view.now, tuple(cells)))]


def settings_of(view: View, args: Mapping[str, Any]) -> Settings:
    """Настройки плагина с полями операции поверх них; прочие аргументы не учитываются."""
    given = {name: args[name] for name in Settings.model_fields if name in args}
    return Settings.model_validate({**view.settings, **given})


def addresses(view: View, count: int) -> tuple[Order, ...]:
    """Заявки дня с точкой по id, выбранные через равные промежутки по списку."""
    ordered = sorted((order for order in view.all(Order) if order.point is not None), key=lambda item: item.id)
    return tuple(evenly(ordered, count))


def evenly(items: Sequence[Order], count: int) -> list[Order]:
    """count заявок из списка через равные промежутки; больше списка значит все."""
    if count >= len(items):
        return list(items)
    if count == 1:
        return [items[0]]
    step = (len(items) - 1) / (count - 1)
    picked: dict[str, Order] = {}
    for index in range(count):
        item = items[round(index * step)]
        picked.setdefault(item.id, item)
    return list(picked.values())


def moments(view: View, settings: Settings) -> tuple[int, ...]:
    """Минуты настроек от начала смены дня и раньше её конца."""
    start, end = shift(view)
    return tuple(moment for moment in settings.moments if start <= moment < end)


def shift(view: View) -> tuple[int, int]:
    """Начало и конец смены дня по полям инженеров; без полей весь день."""
    spans = [
        (engineer.fields["shift_start"], engineer.fields["shift_end"])
        for engineer in view.all(Engineer)
        if type(engineer.fields.get("shift_start")) is int
        and type(engineer.fields.get("shift_end")) is int
        and engineer.fields["shift_start"] <= engineer.fields["shift_end"]
    ]
    if not spans:
        return 0, DAY_MIN
    return min(start for start, _ in spans), max(end for _, end in spans)


def cell(view: View, plan: Plan, moment: int, address: Order, settings: Settings) -> Cell:
    """Пара момент и адрес: аварийная заявка, пересчёт копии со своим бюджетом, реакция и потерянные заявки."""
    sos = synthetic(view, moment, address, settings)
    event = Event(id=f"{ID}:{moment}:{address.id}", at=moment, kind=ORDER_ADDED, data={"order_id": sos.id})
    outcome = view.replan([event], changes=[Put(sos)], time_limit_s=settings.budget_s)
    if isinstance(outcome, Block):
        return Cell(moment=moment, order_id=address.id, failure=outcome.reason.key)
    start = first_start(outcome, sos.id)
    if start is not None and start < moment:
        return Cell(moment=moment, order_id=address.id, failure=f"{ID}.before-event")
    return Cell(
        moment=moment,
        order_id=address.id,
        reaction=None if start is None else start - moment,
        lost=lost(plan, outcome),
    )


def synthetic(view: View, moment: int, address: Order, settings: Settings) -> Order:
    """Аварийная заявка в точке адреса: навык и длительность из настроек, типы работ как у аварии дня; id свободен."""
    typical = next(
        (
            order
            for order in sorted(view.all(Order), key=lambda item: item.id)
            if order.fields.get("priority") == "urgent" or order.fields.get("skill") == settings.skill
        ),
        None,
    )
    copied = {name: typical.fields[name] for name in COPIED_FIELDS if typical and name in typical.fields}
    fields = {**copied, "priority": "urgent", "skill": settings.skill, "duration_min": settings.duration_min}
    base = f"SOS-STRESS-{moment}-{address.id}"
    order_id = next(
        candidate
        for candidate in (base, *(f"{base}-{index}" for index in range(1, 1000)))
        if view.get(Order, candidate) is None
    )
    return Order(id=order_id, point=address.point, fields=fields)


def first_start(outcome: Outcome, order_id: str) -> int | None:
    """Первое начало работ по аварии в оценке пересчёта; не поставлена в этом расчёте: None."""
    starts = [
        visit.start
        for route in outcome.evaluation.routes.values()
        for visit in route.visits
        if visit.order_id == order_id
    ]
    return min(starts) if starts else None


def lost(before: Plan, outcome: Outcome) -> int:
    """Заявки плана, которые пересчёт ещё мог ставить, но не поставил; отменённые и сделанные до момента не в счёт."""
    open_orders = {spec.id for spec in outcome.instance.orders}
    return len((placed(before) & open_orders) - placed(outcome.plan))


def placed(plan: Plan) -> set[str]:
    """Заявки, поставленные в план."""
    return {order_id for orders in plan.routes.values() for order_id in orders}


def report_of(plan: Plan, made: str, cells: tuple[Cell, ...]) -> Report:
    """Отчёт версии плана: таблица худшими вперёд, худшие момент и адрес без сбоев пересчёта, число сбоев."""
    ordered = sorted_cells(cells)
    worst = next((item for item in ordered if item.failure is None), None)
    return Report(
        id=plan.id,
        version=plan.version,
        made=made,
        cells=ordered,
        worst_at=worst.moment if worst else None,
        worst_address=worst.order_id if worst else None,
        failed=sum(item.failure is not None for item in cells),
    )
