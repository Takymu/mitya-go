"""kernel.tree: папки, проекты и планы для левой панели."""

from __future__ import annotations

from collections.abc import Iterable
from itertools import groupby

from planner.kernel.changes import Actor
from planner.kernel.evaluation import Metric
from planner.kernel.records import Day, Plan
from planner.kernel.runtime.commands import Rejected
from planner.kernel.runtime.day import recommended
from planner.kernel.runtime.view import Runtime
from planner.kernel.views import DayNode, Folder, NoArgs, PlanRow, PlanTree


def read(runtime: Runtime, actor: Actor, args: NoArgs) -> PlanTree | Rejected:
    """store.days по дате в папках по Day.folder (без папки последней), планы дня с сохранёнными показателями версии."""
    days = sorted(runtime.store.days(), key=lambda day: (day.folder is None, day.folder or ""))
    folders = groupby(days, key=lambda day: day.folder)
    return PlanTree(folders=tuple(_folder(runtime, name, group) for name, group in folders))


def _folder(runtime: Runtime, name: str | None, days: Iterable[Day]) -> Folder:
    return Folder(name=name, days=tuple(_node(runtime, day) for day in days))


def _node(runtime: Runtime, day: Day) -> DayNode:
    plans = runtime.store.records(day.id).all(Plan)
    best = _recommended(runtime, plans)
    rows = (PlanRow(plan=plan, metrics=_metrics(runtime, plan), recommended=plan.id in best) for plan in plans)
    return DayNode(day=day, plans=tuple(rows))


def _recommended(runtime: Runtime, plans: Iterable[Plan]) -> set[str]:
    """Рекомендуемый план каждой группы из 2 и больше планов."""
    groups: dict[str, list[Plan]] = {}
    for plan in plans:
        groups.setdefault(plan.group_id or plan.id, []).append(plan)
    return {recommended(runtime, group).id for group in groups.values() if len(group) > 1}


def _metrics(runtime: Runtime, plan: Plan) -> tuple[Metric, ...]:
    stored = runtime.store.cached(plan.id, plan.version)
    return stored.metrics if stored else ()
