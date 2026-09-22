"""Почему заявка не назначена — иерархия причин (DESIGN.md §10.2, ТЗ §2.2).

ТЗ требует показать неназначенные заявки «в явном виде» и назвать причину
по каждой понятным диспетчеру языком. Причина ищется от самой общей к самой
частной: сначала «вообще некому», потом «некому в это время», и лишь в конце
«все заняты» — так диспетчер сразу понимает, нанимать ли человека с навыком
или просто добавить смену.
"""

from __future__ import annotations

from planner.core.models import (
    SKILL_RU,
    TRANSPORT_RU,
    Worker,
    Job,
    ReasonCode,
    Route,
    Unassigned,
)
from planner.core.timeutil import min_to_hhmm
from planner.core.validate import Geo, StartState, first_blocking_violation


def _plural(count: int, one: str, few: str, many: str) -> str:
    if count % 10 == 1 and count % 100 != 11:
        return one
    if 2 <= count % 10 <= 4 and not 12 <= count % 100 <= 14:
        return few
    return many


def can_serve_alone(geo: Geo, worker: Worker, job: Job) -> ReasonCode | None:
    """Может ли инженер выполнить заявку, будь она у него единственной.

    Отделяет «физически невозможно» от «не хватило места в расписании»:
    если и в одиночку не получается, виноваты навык, транспорт, смена
    или расстояние, а не загрузка.
    """
    if job.skill not in worker.skills:
        return ReasonCode.NO_SKILL
    if job.required_transport is not None and job.required_transport != worker.mode:
        return ReasonCode.NO_TRANSPORT

    # Оборудование выдаётся утром на весь день (эксперты, п.4): если заявке
    # нужно больше, чем бригада вообще берёт с собой, она невыполнима в принципе.
    stock = geo.equipment_stock(worker.id)
    for kind, count in geo.equipment_needs(job.id).items():
        if count > stock.get(kind, 0):
            return ReasonCode.NO_EQUIPMENT

    _, travel_min = geo.leg(worker, geo.start_node(worker), geo.node(job.id))
    earliest = max(job.window_start_min, worker.available_from_min + travel_min)
    latest = min(job.window_end_min, worker.available_to_min - job.service_min)
    if earliest <= latest:
        return None
    # Смена целиком не пересекается с окном либо работа не успевает завершиться.
    if worker.available_to_min - job.service_min < job.window_start_min:
        return ReasonCode.AVAILABILITY
    if worker.available_from_min >= job.window_end_min:
        return ReasonCode.AVAILABILITY
    # Смена пересекается с окном, но дорога съедает остаток.
    if worker.available_from_min + travel_min > job.window_end_min:
        return ReasonCode.UNREACHABLE
    return ReasonCode.AVAILABILITY


def diagnose(
    geo: Geo,
    job: Job,
    routes: list[Route] | None = None,
    starts: dict[str, StartState] | None = None,
) -> Unassigned:
    """Определяет причину и формулирует её для диспетчера."""
    if not job.has_coords:
        return Unassigned(
            job_id=job.id,
            reason_code=ReasonCode.NO_COORDS,
            reason="не удалось определить координаты адреса — заявку нужно уточнить вручную",
        )

    workers = geo.scenario.workers
    skill_ru = SKILL_RU[job.skill]

    verdicts = {e.id: can_serve_alone(geo, e, job) for e in workers}
    capable = [e for e in workers if verdicts[e.id] is None]

    if not capable:
        with_skill = [e for e in workers if job.skill in e.skills]
        if not with_skill:
            return Unassigned(
                job_id=job.id,
                reason_code=ReasonCode.NO_SKILL,
                reason=f"ни у одного инженера нет навыка «{skill_ru}»",
            )

        blocked = [verdicts[e.id] for e in with_skill]
        if all(code is ReasonCode.NO_EQUIPMENT for code in blocked):
            from planner.ingest.equipment import describe_needs

            return Unassigned(
                job_id=job.id,
                reason_code=ReasonCode.NO_EQUIPMENT,
                reason=(
                    f"для заявки нужно {describe_needs(geo.equipment_needs(job.id), geo.equipment)}, "
                    "а бригады столько с собой не берут — нужно увеличить утренний запас"
                ),
            )

        if all(code is ReasonCode.NO_TRANSPORT for code in blocked):
            required = TRANSPORT_RU[job.required_transport] if job.required_transport else "—"
            have = ", ".join(sorted({TRANSPORT_RU[e.mode] for e in with_skill}))
            return Unassigned(
                job_id=job.id,
                reason_code=ReasonCode.NO_TRANSPORT,
                reason=(
                    f"заявке нужен транспорт «{required}», "
                    f"а инженеры с навыком «{skill_ru}» передвигаются так: {have}"
                ),
            )

        suitable = [e for e in with_skill if verdicts[e.id] is not ReasonCode.NO_TRANSPORT]
        if suitable and all(verdicts[e.id] is ReasonCode.UNREACHABLE for e in suitable):
            nearest = min(
                suitable,
                key=lambda e: geo.leg(e, geo.start_node(e), geo.node(job.id))[1],
            )
            km, minutes = geo.leg(nearest, geo.start_node(nearest), geo.node(job.id))
            return Unassigned(
                job_id=job.id,
                reason_code=ReasonCode.UNREACHABLE,
                reason=(
                    f"до адреса {km:.0f} км: даже самый быстрый инженер с навыком «{skill_ru}» "
                    f"({TRANSPORT_RU[nearest.mode]}) доедет за {minutes} мин "
                    f"и не успеет к концу окна {job.window_end}"
                ),
            )

        shifts = sorted({f"{e.available_from}–{e.available_to}" for e in suitable or with_skill})
        return Unassigned(
            job_id=job.id,
            reason_code=ReasonCode.AVAILABILITY,
            reason=(
                f"окно {job.window_start}–{job.window_end} и {job.service_min} мин работы "
                f"не помещаются в смены инженеров с навыком «{skill_ru}» ({', '.join(shifts)})"
            ),
        )

    # Навык, транспорт, смена и расстояние позволяют — значит, не хватило места.
    return Unassigned(
        job_id=job.id,
        reason_code=ReasonCode.NO_SLOT,
        reason=_capacity_reason(geo, job, capable, routes or [], starts),
    )


def _capacity_reason(
    geo: Geo,
    job: Job,
    capable: list[Worker],
    routes: list[Route],
    starts: dict[str, StartState] | None,
) -> str:
    by_worker = {route.worker_id: route for route in routes}
    count = len(capable)
    skill_ru = SKILL_RU[job.skill]
    window = f"в окно {job.window_start}–{job.window_end}"
    if count == 1:
        head = f"единственный инженер с навыком «{skill_ru}» занят {window}"
    else:
        who = _plural(count, "инженер", "инженера", "инженеров")
        head = f"все {count} {who} с навыком «{skill_ru}» заняты {window}"

    details: list[str] = []
    for worker in capable[:3]:
        route = by_worker.get(worker.id)
        job_ids = route.job_ids if route else []
        blocking = first_blocking_violation(
            geo, worker, job_ids, job.id, (starts or {}).get(worker.id)
        )
        if blocking is None:
            continue
        if route and route.stops:
            details.append(f"{worker.name} освобождается в {route.end_time} — {blocking.text}")
        else:
            details.append(f"{worker.name}: {blocking.text}")

    if not details:
        return head
    return head + ": " + "; ".join(details)


def diagnose_all(
    geo: Geo,
    job_ids: list[str],
    routes: list[Route] | None = None,
    starts: dict[str, StartState] | None = None,
) -> list[Unassigned]:
    return [diagnose(geo, geo.jobs[job_id], routes, starts) for job_id in job_ids]


def extra_workers_needed(geo: Geo, unassigned: list[Unassigned]) -> int:
    """Сколько инженеров не хватило, чтобы выполнить всё (DESIGN.md §10.3).

    Жадно укладываем неназначенные заявки на виртуальных универсалов
    с автомобилем и широкой сменой. Постановщик на сессии вопросов и ответов
    прямо назвал такую формулировку желаемой: «нужно ещё плюс N исполнителей».
    """
    pending = [
        u.job_id
        for u in unassigned
        if u.reason_code in (ReasonCode.NO_SLOT, ReasonCode.AVAILABILITY, ReasonCode.UNREACHABLE)
    ]
    if not pending:
        return 0

    from planner.core.models import Worker, Point, Skill, Transport

    available_from = min((e.available_from_min for e in geo.scenario.workers), default=540)
    available_to = max((e.available_to_min for e in geo.scenario.workers), default=1380)
    template = Worker(
        id="virtual",
        name="дополнительный инженер",
        skills=list(Skill),
        mode=Transport.CAR,
        available_from=min_to_hhmm(available_from),
        available_to=min_to_hhmm(available_to),
        start=Point(
            address=geo.scenario.base.address,
            lat=geo.scenario.base.lat,
            lon=geo.scenario.base.lon,
        ),
    )

    pending.sort(key=lambda job_id: geo.jobs[job_id].window_start_min)
    buckets: list[list[str]] = []
    for job_id in pending:
        for bucket in buckets:
            placed = best_insertion_position(geo, template, bucket, job_id)
            if placed is not None:
                bucket.insert(placed, job_id)
                break
        else:
            buckets.append([job_id])
    return len(buckets)


def best_insertion_position(geo: Geo, worker: Worker, job_ids: list[str], candidate: str):
    from planner.core.validate import best_insertion

    found = best_insertion(geo, worker, job_ids, candidate)
    return None if found is None else found[0]
