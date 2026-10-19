"""kernel.compare: сравнение двух планов для Анализа, карточки решения и приложения инженера."""

from __future__ import annotations

from planner.kernel.changes import Actor
from planner.kernel.runtime.commands import Rejected
from planner.kernel.runtime.view import Runtime
from planner.kernel.views import CompareArgs, CompareView


def read(runtime: Runtime, actor: Actor, args: CompareArgs) -> CompareView | Rejected:
    """Оценки A и B, разница показателей по better, нарушения, поток заявок, изменения от shift_min; plan.missing."""
    raise NotImplementedError
