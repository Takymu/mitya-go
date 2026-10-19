"""kernel.paths: линии маршрутов плана для карты."""

from __future__ import annotations

from planner.kernel.api import Line
from planner.kernel.changes import Actor
from planner.kernel.records import Engineer, Order, Route
from planner.kernel.runtime.commands import Rejected
from planner.kernel.runtime.day import schedule
from planner.kernel.runtime.read.plan import mode_of, open_plan, start_of
from planner.kernel.runtime.view import Runtime, RuntimeView
from planner.kernel.views import PathsView, PlanArgs, PlanRef


def read(runtime: Runtime, actor: Actor, args: PlanArgs) -> PathsView | Rejected:
    """view.path(вид инженера, старт и точки визитов) по маршрутам плана; без плана пусто; day.missing, plan.missing."""
    view = open_plan(runtime, actor, args.day_id, args.plan_id)
    if isinstance(view, Rejected):
        return view
    if view.plan is None:
        return PathsView(plan=None, legs={})
    routes = schedule(runtime, view.records, view.plan).routes
    drawn = {engineer_id: _legs(view, route) for engineer_id, route in routes.items() if route.visits}
    return PathsView(
        plan=PlanRef(id=view.plan.id, version=view.plan.version),
        legs={engineer_id: legs for engineer_id, legs in drawn.items() if legs is not None},
    )


def _legs(view: RuntimeView, route: Route) -> tuple[Line, ...] | None:
    """Отрезок i к визиту i от старта дня, если визит 0 сделан, иначе от старта сборки; без старта не рисуется."""
    engineer = view.get(Engineer, route.engineer_id)
    if engineer is None:
        return None
    start = view.start_point(engineer) if route.visits[0].frozen else start_of(view, engineer)
    orders = (view.get(Order, visit.order_id) for visit in route.visits)
    points = (start.point if start else None, *(order.point if order else None for order in orders))
    return None if None in points else view.path(mode_of(view, engineer), points)
