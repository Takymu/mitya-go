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

from planner.core.models import (
    PRIORITY_RU,
    SKILL_RU,
    TRANSPORT_RU,
    Worker,
    Job,
    Plan,
    Route,
    Stop,
)
from planner.core.reasons import _plural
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

    from planner.ingest.equipment import describe_needs

    needs = geo.equipment_needs(job_id)
    position = route.stops.index(stop)
    taken: dict[str, int] = {}
    for earlier in route.stops[: position + 1]:
        for kind, count in geo.equipment_needs(earlier.job_id).items():
            taken[kind] = taken.get(kind, 0) + count
    stock = geo.equipment_stock(worker.id)

    if needs:
        spent = ", ".join(
            f"{geo.equipment.title(kind)} {taken.get(kind, 0)} из {stock.get(kind, 0)}"
            for kind in sorted(needs)
        )
        equipment_text = f"Оборудование: нужен {describe_needs(needs, geo.equipment)}; израсходовано {spent}"
    else:
        equipment_text = "Оборудование — не требуется"

    checks = [
        Check(True, f"Навык «{SKILL_RU[job.skill]}» — есть (навыки инженера: {worker.skills_ru})"),
        Check(
            True,
            f"Транспорт — {_transport_check(job, worker)}",
        ),
        Check(
            True,
            f"Окно {job.window_start}–{job.window_end}: прибытие {stop.arrival}"
            + (f", ожидание {stop.wait_min} мин" if stop.wait_min else "")
            + f", начало {stop.start}",
        ),
        Check(
            True,
            f"Смена {worker.available_from}–{worker.available_to}: "
            f"маршрут завершается в {route.end_time}",
        ),
        Check(True, equipment_text),
    ]

    headline = (
        f"{worker.name} ({TRANSPORT_RU[worker.mode]}) · "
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


def _transport_check(job: Job, worker: Worker) -> str:
    if job.required_transport is None:
        return f"ограничения нет (инженер: {TRANSPORT_RU[worker.mode]})"
    return (
        f"заявке нужен «{TRANSPORT_RU[job.required_transport]}», "
        f"у инженера он и есть"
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
    no_skill = 0

    for worker in geo.scenario.workers:
        if worker.id == chosen.id:
            continue
        if job.skill not in worker.skills or (
            job.required_transport is not None and job.required_transport != worker.mode
        ):
            no_skill += 1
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
        cheaper.append((found[1], f"{worker.name} — +{found[1]:.1f} км к его маршруту"))

    cheaper.sort(key=lambda item: item[0])
    lines = [text for _, text in cheaper[:MAX_ALTERNATIVES]]
    lines += blocked[: max(0, MAX_ALTERNATIVES - len(lines))]
    if no_skill:
        word = _plural(no_skill, "инженер", "инженера", "инженеров")
        lines.append(f"ещё {no_skill} {word} — не подходят по навыку или транспорту")

    if cheaper:
        best_delta = cheaper[0][0]
        why = (
            f"Выбран как исполнитель с наименьшим приростом маршрута: "
            f"ближайшая альтернатива добавила бы {best_delta:.1f} км."
        )
    elif blocked:
        why = "Выбран как единственный, кто успевает к заявке без нарушения окна и смены."
    else:
        why = "Единственный инженер с нужным навыком и транспортом."
    return lines, why


def explain_route(geo: Geo, route: Route) -> str:
    """Короткая сводка по маршруту инженера."""
    worker = geo.workers[route.worker_id]
    if not route.stops:
        return f"{worker.name}: заявок нет."

    shift = max(worker.available_to_min - worker.available_from_min, 1)
    load = round(100 * (route.work_min + route.travel_min) / shift)
    districts: list[str] = []
    for stop in route.stops:
        district = geo.jobs[stop.job_id].district
        if district and (not districts or districts[-1] != district):
            districts.append(district)

    count = len(route.stops)
    word = _plural(count, "заявка", "заявки", "заявок")
    text = (
        f"{worker.name} ({TRANSPORT_RU[worker.mode]}): {count} {word}, "
        f"{route.distance_km:.1f} км, {fmt_minutes(route.travel_min)} в пути"
    )
    if route.wait_min:
        text += f", {fmt_minutes(route.wait_min)} ожидания"
    text += f", смена загружена на {load}%."
    if districts:
        text += " Порядок задают временные окна: " + " → ".join(districts[:5]) + "."
    return text


def explain_plan(geo: Geo, plan: Plan) -> str:
    """Сводка по плану целиком — то, что диспетчер читает первым."""
    m = plan.metrics
    parts = [
        f"Задействовано {m.workers_used} из {m.workers_total} инженеров. "
        f"Назначено {m.assigned} из {m.jobs_total} заявок."
    ]
    if m.urgent_total:
        parts.append(f"Срочных выполнено {m.urgent_assigned} из {m.urgent_total}.")

    if plan.unassigned:
        from collections import Counter

        by_reason = Counter(u.reason_code.value for u in plan.unassigned)
        titles = {
            "NO_SLOT": "не хватило мощности",
            "NO_SKILL": "нет навыка",
            "NO_TRANSPORT": "нет нужного транспорта",
            "AVAILABILITY": "окно не попадает в смены",
            "UNREACHABLE": "слишком далеко",
            "NO_COORDS": "нет координат",
        }
        listed = ", ".join(
            f"{count} — {titles.get(code, code)}" for code, count in by_reason.most_common()
        )
        parts.append(f"Не назначено {len(plan.unassigned)}: {listed}.")
        if m.extra_workers_needed:
            word = _plural(m.extra_workers_needed, "инженер", "инженера", "инженеров")
            parts.append(
                f"Чтобы выполнить всё, нужно ещё {m.extra_workers_needed} {word}."
            )
    else:
        parts.append("Все заявки распределены.")

    parts.append(
        f"Суммарный пробег {m.distance_total_km:.0f} км "
        f"({m.distance_per_job_km:.1f} км на заявку)."
    )
    return " ".join(parts)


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


def timeline_summary(geo: Geo, route: Route) -> list[str]:
    """Маршрут строками «кто, куда, во сколько» — для таблицы и печати."""
    lines: list[str] = []
    for stop in route.stops:
        job = geo.jobs[stop.job_id]
        lines.append(
            f"{stop.seq:>2}. {stop.start}–{stop.finish}  {job.id:<8} "
            f"{SKILL_RU[job.skill]:<24} {job.district:<26} {job.address}"
        )
    return lines


def describe_job(job: Job) -> str:
    return (
        f"{job.id} · {job.work_type} / {job.description} · "
        f"{SKILL_RU[job.skill]} · {PRIORITY_RU[job.priority]} · "
        f"окно {job.window_start}–{job.window_end} · {job.service_min} мин · "
        f"{job.district}, {job.address}"
    )


def minutes_between(start: str, finish: str) -> int:
    return hhmm_to_min(finish) - hhmm_to_min(start)
