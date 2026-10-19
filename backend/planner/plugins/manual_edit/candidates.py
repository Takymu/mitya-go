"""Кандидаты переноса: лучшее место заявки у каждого инженера с прибытием, пробегом и сдвигами по валидатору."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, Field

from planner.kernel import FROZEN
from planner.kernel.api import View
from planner.kernel.evaluation import Evaluation
from planner.kernel.messages import Message, message
from planner.kernel.records import Engineer
from planner.plugins.manual_edit.edits import ID, blocked, donor, placed, without


class CandidatesArgs(BaseModel):
    """Заявка, для которой ищутся места; план и минута курсора идут в запросе базы."""

    model_config = FROZEN

    order_id: str = Field(min_length=1)


class Shift(BaseModel):
    """Заявка, у которой сдвинулось начало работы: минуты дня до переноса и после."""

    model_config = FROZEN

    order_id: str
    before: int
    after: int


class Candidate(BaseModel):
    """Инженер для переноса: годится ли, причина, место, прибытие и начало, пробег, сдвиги и порядок двух маршрутов."""

    model_config = FROZEN

    engineer_id: str
    feasible: bool
    reason: Message | None = None
    position: int | None = None
    arrive: int | None = None
    start: int | None = None
    added_m: int | None = None
    removed_m: int = 0
    shifted: tuple[Shift, ...] = ()
    preview: dict[str, tuple[str, ...]] = {}


def candidates(args: Mapping[str, Any], view: View) -> list[Candidate]:
    """Строка на каждого инженера, сначала годные по изменению пробега двух маршрутов."""
    if view.plan is None:
        raise ValueError(message(ID, "no-plan"))
    order_id = args["order_id"]
    before = view.evaluate(view.plan.routes)
    rest = view.evaluate(without(view.plan.routes, order_id))
    spec = next((item for item in view.instance().orders if item.id == order_id), None)
    allowed = spec.allowed if spec else None
    rows = [
        _row(engineer.id, order_id, before, rest, view, allowed is None or engineer.id in allowed)
        for engineer in view.all(Engineer)
    ]
    return sorted(rows, key=lambda row: (not row.feasible, (row.added_m or 0) - row.removed_m))


def _row(engineer_id: str, order_id: str, before: Evaluation, rest: Evaluation, view: View, allowed: bool) -> Candidate:
    """Лучшее место у инженера или причина, по которой он заявку не возьмёт; rest это план без заявки."""
    source = donor(view.plan.routes, order_id, engineer_id)
    removed_m = _distance(before, source) - _distance(rest, source)
    routes = without(view.plan.routes, order_id, {source})
    found = blocked(order_id, engineer_id, view) or placed(routes, engineer_id, order_id, view, before, allowed)
    if isinstance(found, Message):
        return Candidate(engineer_id=engineer_id, feasible=False, reason=found, removed_m=removed_m)
    option, evaluation = found
    route = evaluation.routes[engineer_id]
    visit = next(visit for visit in route.visits if visit.order_id == order_id)
    return Candidate(
        engineer_id=engineer_id,
        feasible=True,
        position=option[engineer_id].index(order_id),
        arrive=visit.arrive,
        start=visit.start,
        added_m=route.distance_m - _distance(rest, engineer_id),
        removed_m=removed_m,
        shifted=_shifted(before, evaluation),
        preview={key: option[key] for key in (source, engineer_id) if key},
    )


def _shifted(before: Evaluation, after: Evaluation) -> tuple[Shift, ...]:
    """Заявки с другим началом работы после переноса."""
    starts = {visit.order_id: visit.start for route in before.routes.values() for visit in route.visits}
    return tuple(
        Shift(order_id=visit.order_id, before=starts[visit.order_id], after=visit.start)
        for route in after.routes.values()
        for visit in route.visits
        if visit.order_id in starts and visit.start != starts[visit.order_id]
    )


def _distance(evaluation: Evaluation, engineer_id: str | None) -> int:
    """Пробег маршрута инженера в оценке; нет маршрута: 0."""
    route = evaluation.routes.get(engineer_id) if engineer_id else None
    return route.distance_m if route else 0
