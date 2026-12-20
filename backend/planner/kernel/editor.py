"""Пункты продовых редакторов из решения 23: длинные операции, уведомления, общее выделение, ссылка на состояние."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from planner.kernel import FROZEN
from planner.kernel.changes import Actor
from planner.kernel.messages import Message


class Operation(BaseModel):
    """Длинная операция: ход от 0 до 1, отмена и итог; поток событий отдаёт её состояния."""

    model_config = FROZEN

    id: str
    kind: str
    actor: Actor
    state: Literal["running", "done", "failed", "cancelled"] = "running"
    progress: float | None = Field(default=None, ge=0, le=1)
    message: Message | None = None
    result: str | None = None


class Selection(BaseModel):
    """Одно общее выделение для всех видов."""

    model_config = FROZEN

    orders: tuple[str, ...] = ()
    engineers: tuple[str, ...] = ()


class UrlState(BaseModel):
    """Состояние в ссылке: ?day=<id>&plan=<id>&orders=a,b&engineers=x,y&at=<минута>&page=<plugin-id>.<страница>."""

    model_config = FROZEN

    day: str | None = None
    plan: str | None = None
    selection: Selection = Selection()
    at: int | None = None
    page: str | None = None


class Notification(BaseModel):
    """Уведомление о конце длинной операции или событии дня со ссылкой на состояние."""

    model_config = FROZEN

    id: str
    at: str
    message: Message
    link: UrlState | None = None
