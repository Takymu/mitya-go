"""kernel.plan: план дня с плановым расписанием валидатора для Планирования, Дня и трея KPI."""

from __future__ import annotations

from planner.kernel.changes import Actor
from planner.kernel.runtime.commands import Rejected
from planner.kernel.runtime.view import Runtime
from planner.kernel.views import PlanArgs, PlanView


def read(runtime: Runtime, actor: Actor, args: PlanArgs) -> PlanView | Rejected:
    """План plan_id или выбранный, оценка из кэша или view.evaluate, instance, start_point, explain, журнал."""
    raise NotImplementedError
