"""Базовый вариант планирования — дословно по ТЗ §2.3.

    «Для единого сравнения базовый вариант задаётся так: заявки обрабатываются
    по порядку поступления и назначаются первому по порядку во входных данных
    доступному инженеру, который удовлетворяет обязательным ограничениям;
    порядок посещения соответствует порядку назначения. Глобальная оптимизация
    в базовом варианте не выполняется.»

    На сессии вопросов и ответов прозвучало, что «базового сценария как такового
    нет», но ТЗ §8.1 прямо спрашивает: «Есть ли сравнение с базовым планированием
    по двум обязательным метрикам?» — поэтому базовый вариант реализован
    буквально по тексту задания и служит точкой отсчёта в демонстрации.
"""

from __future__ import annotations

from planner.core import metrics as metrics_module
from planner.core import reasons
from planner.core.models import Plan, PlanParams, Scenario
from planner.core.validate import Geo, can_append, evaluate


def plan(
    scenario: Scenario,
    geo: Geo | None = None,
    plan_id: str = "baseline",
    params: PlanParams | None = None,
) -> Plan:
    geo = geo or Geo(scenario)
    assignment: dict[str, list[str]] = {worker.id: [] for worker in scenario.workers}
    unassigned_ids: list[str] = []

    # Порядок заявок — как во входном файле; порядок инженеров — как в справочнике.
    for job in scenario.jobs:
        for worker in scenario.workers:
            if can_append(geo, worker, assignment[worker.id], job.id):
                assignment[worker.id].append(job.id)
                break
        else:
            unassigned_ids.append(job.id)

    routes, violations = evaluate(geo, assignment)
    if violations:
        raise AssertionError(
            "базовый вариант построил недопустимый план: "
            + "; ".join(v.text for v in violations[:3])
        )

    unassigned = reasons.diagnose_all(geo, unassigned_ids, routes)
    result = Plan(
        id=plan_id,
        scenario_id=scenario.id,
        kind="baseline",
        params=params or PlanParams(objective="min_workers"),
        planned_from=min(
            (e.available_from for e in scenario.workers), default="00:00"
        ),
        routes=routes,
        unassigned=unassigned,
    )
    result.metrics = metrics_module.compute(
        scenario, routes, unassigned, reasons.extra_workers_needed(geo, unassigned), geo.domain
    )
    result.plan_explanation = (
        "Базовый вариант по ТЗ §2.3: заявки в порядке поступления, "
        "каждая — первому подходящему инженеру, без оптимизации маршрута."
    )
    return result
