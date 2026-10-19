"""kernel.day: состояние дня в секунду T для Дня и курсора времени."""

from __future__ import annotations

from planner.kernel.changes import Actor
from planner.kernel.runtime.commands import Rejected
from planner.kernel.runtime.view import Runtime
from planner.kernel.views import DayArgs, DayView


def read(runtime: Runtime, actor: Actor, args: DayArgs) -> DayView | Rejected:
    """day.state_at в at_s или часы дня, занятие по расписанию выбранного плана, view.actual, события; day.missing."""
    raise NotImplementedError
