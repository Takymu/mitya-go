"""Общее состояние исполнения для ручных изменений и проверок маршрута."""

from __future__ import annotations

from planner.core.models import EngineerUnavailableEvent, Plan
from planner.core.timeutil import hhmm_to_min
from planner.core.validate import Geo, StartState


def manual_starts(geo: Geo, plan: Plan, at_time: str | None = None) -> dict[str, StartState]:
    from planner.core import personnel
    completed = [hhmm_to_min(work["finished_at"]) for work in personnel.facts(geo.scenario)]
    if at_time is None and plan.event is None and not completed and not any(s.locked for r in plan.routes for s in r.stops):
        return {}
    from planner.core.replan import freeze

    at = max(hhmm_to_min(plan.planned_from), hhmm_to_min(at_time or plan.planned_from), max(completed, default=0))
    starts = freeze(geo, plan, at).starts
    if isinstance(plan.event, EngineerUnavailableEvent):
        starts[plan.event.engineer_id].closed = True
    return starts


def locked_ids(starts: dict[str, StartState]) -> set[str]:
    return {stop.order_id for state in starts.values() for stop in state.locked_stops}
