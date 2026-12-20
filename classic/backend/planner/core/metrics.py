"""Метрики плана и сравнение с базовым вариантом (DESIGN.md §8, ТЗ §2.3).

Две метрики обязательны по ТЗ:
  * выполнение всех заявок наименьшим количеством персонала — число уникальных
    исполнителей, которым назначена хотя бы одна заявка;
  * пробег по маршруту каждого исполнителя — отдельно и суммарно по плану.

Остальные считаем дополнительно: ТЗ §2.3 это прямо разрешает, а диспетчеру
они нужны, чтобы понять, почему план именно такой.
"""

from __future__ import annotations

from dataclasses import dataclass

from planner.core import registry
from planner.core import texts as texts_module
from planner.core.domain import DomainPlugin
from planner.core.models import Metrics, Plan, Route, Scenario, Unassigned
from planner.core.timeutil import hhmm_to_min

#: Запас до конца окна, ниже которого визит считаем рискованным по опозданию.
LATE_RISK_MARGIN_MIN = 15


def compute(
    scenario: Scenario,
    routes: list[Route],
    unassigned: list[Unassigned],
    extra_workers_needed: int = 0,
    domain: DomainPlugin | None = None,
) -> Metrics:
    jobs = scenario.jobs_by_id
    workers = scenario.workers_by_id
    assigned_ids = {stop.job_id for route in routes for stop in route.stops}

    used = [route for route in routes if route.stops]
    distance_by_worker = {route.worker_id: round(route.distance_km, 2) for route in used}

    utilization: dict[str, float] = {}
    for route in used:
        worker = workers.get(route.worker_id)
        if worker is None:
            continue
        shift = max(worker.available_to_min - worker.available_from_min, 1)
        utilization[route.worker_id] = round((route.work_min + route.travel_min) / shift, 3)

    late_risk = 0
    for route in routes:
        for stop in route.stops:
            job = jobs.get(stop.job_id)
            if job is None:
                continue
            if job.window_end_min - hhmm_to_min(stop.start) < LATE_RISK_MARGIN_MIN:
                late_risk += 1

    rescheduled = sum(1 for route in routes for stop in route.stops if stop.late_min > 0)
    # Очерёдность знает предметная область. «Срочные» для ядра — задания
    # классов, которые надо начать как можно раньше.
    priority = (domain or registry.resolve(scenario)).priority
    jobs_by_priority = {c.code: 0 for c in priority.classes}
    assigned_by_priority = {c.code: 0 for c in priority.classes}
    asap: set[str] = {c.code for c in priority.classes if c.asap}
    for job in scenario.jobs:
        code = priority.of(job).code
        jobs_by_priority[code] += 1
        if job.id in assigned_ids:
            assigned_by_priority[code] += 1
    total_km = sum(route.distance_km for route in used)
    per_job = round(total_km / len(assigned_ids), 2) if assigned_ids else 0.0

    return Metrics(
        jobs_total=len(scenario.jobs),
        assigned=len(assigned_ids),
        unassigned=len(unassigned),
        urgent_total=sum(jobs_by_priority[code] for code in asap),
        urgent_assigned=sum(assigned_by_priority[code] for code in asap),
        jobs_by_priority=jobs_by_priority,
        assigned_by_priority=assigned_by_priority,
        workers_total=len(scenario.workers),
        workers_used=len(used),
        distance_total_km=round(total_km, 2),
        distance_per_job_km=per_job,
        distance_by_worker=distance_by_worker,
        travel_min_total=sum(route.travel_min for route in used),
        work_min_total=sum(route.work_min for route in used),
        wait_min_total=sum(route.wait_min for route in used),
        utilization_by_worker=utilization,
        extra_workers_needed=extra_workers_needed,
        late_risk=late_risk,
        rescheduled=rescheduled,
    )


@dataclass(frozen=True)
class MetricRow:
    key: str
    title: str
    ours: float
    baseline: float
    delta: float
    better: bool | None
    higher_is_better: bool


#: Порядок строк в таблице сравнения; первые две — обязательные метрики ТЗ.
#: Подписи строк зависят от предметной области («Задействовано инженеров»)
#: и берутся из её словаря.
COMPARISON_ROWS: tuple[tuple[str, bool], ...] = (
    ("workers_used", False),
    ("distance_total_km", False),
    ("distance_per_job_km", False),
    ("assigned", True),
    ("unassigned", False),
    ("urgent_assigned", True),
    ("travel_min_total", False),
    ("wait_min_total", False),
    ("late_risk", False),
)


def compare(ours: Metrics, baseline: Metrics, texts: texts_module.Texts) -> list[MetricRow]:
    """Таблица «наш план / базовый вариант / разница» (ТЗ §4 п.7, §8.1).

    Подписи строк — на языке предметной области («Задействовано инженеров»),
    поэтому шаблоны фраз передаются явно.
    """
    rows: list[MetricRow] = []
    for key, higher_is_better in COMPARISON_ROWS:
        a = float(getattr(ours, key))
        b = float(getattr(baseline, key))
        delta = round(a - b, 2)
        if delta == 0:
            better: bool | None = None
        else:
            better = (delta > 0) if higher_is_better else (delta < 0)
        rows.append(
            MetricRow(
                key=key,
                title=texts.metric_title(key),
                ours=a,
                baseline=b,
                delta=delta,
                better=better,
                higher_is_better=higher_is_better,
            )
        )
    return rows


def comparison_table(ours: Metrics, baseline: Metrics, texts: texts_module.Texts) -> str:
    """Тот же расчёт для вывода в консоль."""
    rows = compare(ours, baseline, texts)
    width = max(len(row.title) for row in rows)
    lines = [f"{'показатель':<{width}}  {'наш план':>10} {'базовый':>10} {'разница':>10}"]
    lines.append("-" * (width + 34))
    for row in rows:
        mark = "" if row.better is None else ("  лучше" if row.better else "  хуже")
        lines.append(
            f"{row.title:<{width}}  {row.ours:>10.2f} {row.baseline:>10.2f} {row.delta:>+10.2f}{mark}"
        )
    return "\n".join(lines)


def is_better(ours: Metrics, baseline: Metrics) -> bool:
    """Лексикографика целевой функции (DESIGN.md §6.1): заявки → инженеры → пробег."""
    if ours.assigned != baseline.assigned:
        return ours.assigned > baseline.assigned
    if ours.workers_used != baseline.workers_used:
        return ours.workers_used < baseline.workers_used
    return ours.distance_total_km < baseline.distance_total_km


def attach(plan: Plan, scenario: Scenario, extra_workers_needed: int = 0) -> Plan:
    plan.metrics = compute(scenario, plan.routes, plan.unassigned, extra_workers_needed)
    return plan
