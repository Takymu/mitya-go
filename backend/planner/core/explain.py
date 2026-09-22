"""Объяснения решений для диспетчера (DESIGN.md §10, ТЗ §2.1.7, §2.4.2, §8.1).

ТЗ требует объяснять результат «понятным пользователю языком»: почему заявка
назначена конкретному инженеру, какие ограничения учтены и почему выбран
такой маршрут. На сессии вопросов и ответов постановщик отдельно просил
не разворачивать весь алгоритм по каждой заявке — «портянку читать не будут».

Отсюда два уровня: строка для таблицы и карточка по клику. Всё собирается
шаблонами из фактов плана, без языковой модели, — значит, воспроизводимо
и не может соврать про то, чего в плане нет.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from collections import Counter

from planner.core.models import (
    Worker,
    Job,
    Plan,
    Route,
    Stop,
)
from planner.core.timeutil import fmt_minutes, hhmm_to_min
from planner.core.validate import Geo, StartState, best_insertion, first_blocking_violation

#: Сколько инженеров-альтернатив показывать поимённо.
MAX_ALTERNATIVES = 3


@dataclass
class Check:
    ok: bool
    text: str


@dataclass
class JobExplanation:
    job_id: str
    worker_id: str
    headline: str
    checks: list[Check] = field(default_factory=list)
    travel: str = ""
    alternatives: list[str] = field(default_factory=list)
    why: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def _previous_point(geo: Geo, route: Route, stop: Stop) -> str:
    position = route.stops.index(stop)
    if position == 0:
        return f"от стартовой точки ({geo.scenario.base.address})"
    previous = geo.jobs[route.stops[position - 1].job_id]
    return f"от предыдущей точки ({previous.id}, {previous.address})"


def explain_job(
    geo: Geo,
    plan: Plan,
    job_id: str,
    starts: dict[str, StartState] | None = None,
) -> JobExplanation:
    """Карточка назначенной заявки: проверки ограничений и сравнение с альтернативами."""
    route = next(r for r in plan.routes if any(s.job_id == job_id for s in r.stops))
    stop = next(s for s in route.stops if s.job_id == job_id)
    job = geo.jobs[job_id]
    worker = geo.workers[route.worker_id]

    needs = geo.demand(job_id)
    position = route.stops.index(stop)
    taken: dict[str, int] = {}
    for earlier in route.stops[: position + 1]:
        for kind, count in geo.demand(earlier.job_id).items():
            taken[kind] = taken.get(kind, 0) + count
    stock = geo.capacity(worker)

    if needs:
        spent = ", ".join(
            f"{geo.consumable_title(kind)} {taken.get(kind, 0)} из {stock.get(kind, 0)}"
            for kind in sorted(needs)
        )
        resources_text = geo.texts.resources_check(geo.describe_demand(needs), spent)
    else:
        resources_text = geo.texts.no_resources_needed()

    checks = [
        # Проверки совместимости формулирует предметная область: она знает,
        # что именно проверяет и как это назвать понятным пользователю языком.
        *(Check(True, constraint.explain(worker, job)) for constraint in geo.domain.constraints),
        Check(
            True,
            f"Окно {job.window_start}–{job.window_end}: прибытие {stop.arrival}"
            + (f", ожидание {stop.wait_min} мин" if stop.wait_min else "")
            + f", начало {stop.start}",
        ),
        Check(True, geo.texts.shift_check(worker.available_from, worker.available_to, route.end_time)),
        Check(True, resources_text),
    ]

    headline = (
        f"{worker.name} ({geo.domain.travel.title(worker.mode)}) · "
        f"прибытие {stop.arrival}, работа {stop.start}–{stop.finish}"
    )
    travel = (
        f"Переезд {_previous_point(geo, route, stop)}: "
        f"{stop.travel_km:.1f} км, {fmt_minutes(stop.travel_min)}"
    )

    alternatives, why = _alternatives(geo, plan, job, worker, starts)
    return JobExplanation(
        job_id=job_id,
        worker_id=worker.id,
        headline=headline,
        checks=checks,
        travel=travel,
        alternatives=alternatives,
        why=why,
    )


def _alternatives(
    geo: Geo,
    plan: Plan,
    job: Job,
    chosen: Worker,
    starts: dict[str, StartState] | None,
) -> tuple[list[str], str]:
    """Контрфактическая проверка: во что обошлась бы заявка другим инженерам.

    Это и есть ответ на вопрос ТЗ «почему именно этот инженер»: для каждого
    другого исполнителя ищется самая дешёвая допустимая вставка в его
    итоговый маршрут, и сравнивается прирост пробега.
    """
    routes = {route.worker_id: route for route in plan.routes}
    cheaper: list[tuple[float, str]] = []
    blocked: list[str] = []
    incompatible = 0

    for worker in geo.scenario.workers:
        if worker.id == chosen.id:
            continue
        if geo.rejection(worker, job) is not None:
            incompatible += 1
            continue

        current = routes.get(worker.id)
        job_ids = [o for o in (current.job_ids if current else []) if o != job.id]
        start = (starts or {}).get(worker.id)
        found = best_insertion(geo, worker, job_ids, job.id, start)
        if found is None:
            violation = first_blocking_violation(geo, worker, job_ids, job.id, start)
            if violation is not None:
                blocked.append(f"{worker.name} — {violation.text}")
            continue
        cheaper.append((found[1], geo.texts.alternative_cheaper(worker.name, found[1])))

    cheaper.sort(key=lambda item: item[0])
    lines = [text for _, text in cheaper[:MAX_ALTERNATIVES]]
    lines += blocked[: max(0, MAX_ALTERNATIVES - len(lines))]
    if incompatible:
        lines.append(geo.texts.alternatives_incompatible(incompatible))

    if cheaper:
        why = geo.texts.why_cheapest(cheaper[0][0])
    elif blocked:
        why = geo.texts.why_only_on_time()
    else:
        why = geo.texts.why_only_capable()
    return lines, why


def explain_route(geo: Geo, route: Route) -> str:
    """Короткая сводка по маршруту инженера."""
    worker = geo.workers[route.worker_id]
    if not route.stops:
        return geo.texts.route_empty(worker.name)

    shift = max(worker.available_to_min - worker.available_from_min, 1)
    load = round(100 * (route.work_min + route.travel_min) / shift)
    districts: list[str] = []
    for stop in route.stops:
        district = geo.jobs[stop.job_id].district
        if district and (not districts or districts[-1] != district):
            districts.append(district)

    return geo.texts.route_summary(
        worker.name,
        geo.domain.travel.title(worker.mode),
        len(route.stops),
        route.distance_km,
        fmt_minutes(route.travel_min),
        fmt_minutes(route.wait_min) if route.wait_min else None,
        load,
        districts,
    )


def explain_plan(geo: Geo, plan: Plan) -> str:
    """Сводка по плану целиком — то, что диспетчер читает первым."""
    by_reason = Counter(u.title or u.reason_code.value for u in plan.unassigned)
    return geo.texts.plan_summary(plan.metrics, by_reason.most_common())


def attach(geo: Geo, plan: Plan, starts: dict[str, StartState] | None = None) -> Plan:
    """Наполняет план объяснениями всех трёх уровней."""
    plan.explanations = {
        stop.job_id: explain_job(geo, plan, stop.job_id, starts).to_dict()
        for route in plan.routes
        for stop in route.stops
    }
    plan.route_explanations = {
        route.worker_id: explain_route(geo, route) for route in plan.routes if route.stops
    }
    plan.plan_explanation = explain_plan(geo, plan)
    return plan


def minutes_between(start: str, finish: str) -> int:
    return hhmm_to_min(finish) - hhmm_to_min(start)
