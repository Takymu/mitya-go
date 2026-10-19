"""kernel.paths: линии маршрутов плана для карты."""

from __future__ import annotations

from planner.kernel.changes import Actor
from planner.kernel.runtime.commands import Rejected
from planner.kernel.runtime.view import Runtime
from planner.kernel.views import PlanArgs, PathsView


def read(runtime: Runtime, actor: Actor, args: PlanArgs) -> PathsView | Rejected:
    """view.path(вид инженера, старт и точки визитов) по маршрутам плана; без плана пусто; day.missing, plan.missing."""
    raise NotImplementedError
