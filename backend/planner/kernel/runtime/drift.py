"""Дрейф выбранного плана: расхождение фактов с плановыми этапами, заметки `.stale` и ожидающий черновик."""

from __future__ import annotations

from dataclasses import dataclass

from planner.kernel import KERNEL
from planner.kernel.messages import Message, message
from planner.kernel.records import Plan, StatusFact, Visit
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
        and day.stale(runtime, day_id, plan.basis, plan.id) is None
    ]
    return found[-1] if found else None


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
