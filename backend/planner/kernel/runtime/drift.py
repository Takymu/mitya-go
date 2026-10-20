"""Дрейф выбранного плана: расхождение фактов с плановыми этапами, заметки `.stale` и ожидающий черновик."""

from __future__ import annotations

from dataclasses import dataclass

from planner.kernel import KERNEL
from planner.kernel.changes import Change, Entry, Put
from planner.kernel.messages import Message, message
from planner.kernel.records import Plan, PositionFact, StatusFact, Visit
from planner.kernel.runtime import day
from planner.kernel.runtime.store import STAGES, Records
from planner.kernel.runtime.view import Runtime
from planner.kernel.settings import KernelSettings

ORIGIN = "drift"
NOTE_PREFIX = f"{KERNEL}.drift."
STALE = ".stale"
FIELDS = ("depart", "arrive", "start", "finish")


@dataclass(frozen=True)
class Drift:
    """Причина автоматического пересчёта в виде заметки плана."""

    reason: Message


def settings(runtime: Runtime) -> KernelSettings:
    """Настройки автопересчёта из слоя деплойера с умолчаниями kernel."""
    return KernelSettings.model_validate(runtime.deployer.settings.get(KERNEL, {}))


def detect(runtime: Runtime, day_id: str, plan: Plan, at_s: int, threshold_min: int) -> Drift | None:
    """Дрейф выбранного плана: заметка `.stale`, отставание от непройденного этапа или факт не меньше порога от плана."""
    stale = next((note for note in plan.notes if note.key.endswith(STALE)), None)
    if stale is not None:
        return Drift(message(KERNEL, "drift.house-changed"))
    records = runtime.store.records(day_id)
    planned = day.schedule(runtime, records, plan).routes
    latest = _latest(records, at_s)
    for engineer_id in sorted(planned):
        minutes = _minutes(planned[engineer_id].visits, latest.get(engineer_id), at_s // 60, threshold_min)
        if minutes >= threshold_min:
            return Drift(message(KERNEL, "drift.behind", engineer=engineer_id, minutes=minutes))
        if minutes <= -threshold_min:
            return Drift(message(KERNEL, "drift.ahead", engineer=engineer_id, minutes=-minutes))
    return None


def _minutes(visits: tuple[Visit, ...], fact: StatusFact | None, now_min: int, threshold_min: int) -> int:
    """Отставание от следующего непройденного этапа, если оно не меньше порога, иначе факт минус план этапа."""
    stages = [getattr(visit, name) for visit in visits for name in FIELDS]
    reached, measured = -1, 0
    if fact is not None:
        index = next((index for index, visit in enumerate(visits) if visit.order_id == fact.order_id), None)
        if index is None:
            return 0
        reached = index * len(STAGES) + STAGES.index(fact.status)
        measured = fact.at_s // 60 - stages[reached]
    late = now_min - stages[reached + 1] if reached + 1 < len(stages) else 0
    return late if late >= threshold_min else measured


def pending(runtime: Runtime, day_id: str, base_id: str) -> Plan | None:
    """Последний автоматический черновик этого плана без ответа диспетчера, который ещё можно выбрать."""
    records = runtime.store.records(day_id)
    found = [
        plan
        for plan in records.all(Plan)
        if plan.origin == ORIGIN
        and plan.status == "draft"
        and plan.parent_id == base_id
        and reason(plan)
        and valid(runtime, day_id, plan)
    ]
    return found[-1] if found else None


def valid(runtime: Runtime, day_id: str, plan: Plan) -> bool:
    """Черновик ещё годен, если факты после basis не меняют то, для чего он посчитан."""
    if reason(plan) is None:
        return False
    records = runtime.store.records(day_id)
    parent = records.get(Plan, plan.parent_id) if plan.parent_id else None
    moved = _moved(plan, parent)
    threshold = settings(runtime).drift_min
    for entry in _foreign(runtime, day_id, plan):
        for change in entry.changes:
            if _routine(change):
                continue
            if not isinstance(change, Put) or not isinstance(change.record, StatusFact):
                return False
            if change.record.order_id in moved:
                return False
            if not _status_keeps(runtime, day_id, plan, change.record, threshold):
                return False
    return True


def _foreign(runtime: Runtime, day_id: str, plan: Plan) -> tuple[Entry, ...]:
    later = runtime.store.journal(day_id, plan.basis)
    own = {entry.seq for entry in later if any(_own_plan(change, plan.id) for change in entry.changes)}
    return tuple(entry for entry in later if own.isdisjoint({entry.seq, entry.cause}))


def _routine(change: Change) -> bool:
    if isinstance(change, Put):
        return isinstance(change.record, (Plan, PositionFact))
    return change.kind is Plan


def _own_plan(change: Change, plan_id: str) -> bool:
    return isinstance(change, Put) and isinstance(change.record, Plan) and change.record.id == plan_id


def _moved(plan: Plan, parent: Plan | None) -> set[str]:
    """Заявки, которые черновик поставил другому инженеру, чем план-основа."""
    before = {order: engineer for engineer, orders in (parent.routes if parent else {}).items() for order in orders}
    after = {order: engineer for engineer, orders in plan.routes.items() for order in orders}
    return {order for order in before.keys() | after.keys() if before.get(order) != after.get(order)}


def _status_keeps(runtime: Runtime, day_id: str, plan: Plan, fact: StatusFact, threshold_min: int) -> bool:
    """Факт не расходится с расписанием черновика больше порога."""
    planned = day.schedule(runtime, runtime.store.records(day_id), plan).routes.get(fact.engineer_id)
    if planned is None or fact.status not in STAGES:
        return False
    visit = next((visit for visit in planned.visits if visit.order_id == fact.order_id), None)
    if visit is None:
        return False
    return abs(fact.at_s // 60 - getattr(visit, FIELDS[STAGES.index(fact.status)])) <= threshold_min


def measure(runtime: Runtime, day_id: str, plan: Plan, engineer_id: str, at_s: int, threshold_min: int) -> int:
    """Подписанный дрейф инженера в секунду at_s: отставание плюс, спешка минус."""
    records = runtime.store.records(day_id)
    planned = day.schedule(runtime, records, plan).routes
    visits = planned.get(engineer_id)
    if visits is None:
        return 0
    return _minutes(visits.visits, _latest(records, at_s).get(engineer_id), at_s // 60, threshold_min)


def reason(plan: Plan) -> Message | None:
    """Заметка автопересчёта в плане или None."""
    return next((note for note in plan.notes if note.key.startswith(NOTE_PREFIX)), None)


def _latest(records: Records, at_s: int) -> dict[str, StatusFact]:
    """Последний этапный факт каждого инженера не позже at_s."""
    found: dict[str, StatusFact] = {}
    for fact in records.all(StatusFact):
        if fact.status not in STAGES or fact.at_s > at_s:
            continue
        if fact.engineer_id not in found or fact.at_s > found[fact.engineer_id].at_s:
            found[fact.engineer_id] = fact
    return found
