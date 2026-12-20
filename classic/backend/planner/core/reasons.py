"""Почему заявка не назначена — иерархия причин (DESIGN.md §10.2, ТЗ §2.2).

ТЗ требует показать неназначенные заявки «в явном виде» и назвать причину
по каждой понятным диспетчеру языком. Причина ищется от самой общей к самой
частной: сначала «вообще некому», потом «некому в это время», и лишь в конце
«все заняты» — так диспетчер сразу понимает, нанимать ли человека с навыком
или просто добавить смену.
"""

from __future__ import annotations

from planner.core.models import (
    Worker,
    Job,
    ReasonCode,
    Route,
    Unassigned,
)
from planner.core.validate import Geo, StartState, first_blocking_violation


def _unassigned(geo: Geo, job: Job, code: ReasonCode, reason: str, **params) -> Unassigned:
    return Unassigned(
        job_id=job.id,
        reason_code=code,
        reason=reason,
        params=params,
        title=geo.texts.reason_title(code.value),
    )


def can_serve_alone(geo: Geo, worker: Worker, job: Job) -> ReasonCode | None:
    """Может ли инженер выполнить заявку, будь она у него единственной.

    Отделяет «физически невозможно» от «не хватило места в расписании»:
    если и в одиночку не получается, виноваты навык, транспорт, смена
    или расстояние, а не загрузка.
    """
    if geo.rejection(worker, job) is not None:
        return ReasonCode.INCOMPATIBLE

    # Расходуемый ресурс берут с собой на весь день: если заданию нужно
    # больше, чем исполнитель вообще берёт, оно невыполнимо в принципе.
    stock = geo.capacity(worker)
    for kind, count in geo.demand(job.id).items():
        if count > stock.get(kind, 0):
            return ReasonCode.NO_CAPACITY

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
        return _unassigned(geo, job, ReasonCode.NO_COORDS, geo.texts.no_coords())

    workers = geo.scenario.workers

    verdicts = {e.id: can_serve_alone(geo, e, job) for e in workers}
    capable = [e for e in workers if verdicts[e.id] is None]

    if not capable:
        # Совместимость проверяют ограничения предметной области, в том
        # порядке, в каком она их объявила: от самого общего к частному.
        # Как только очередное отсекает всех, кто до него дошёл, это и есть
        # причина — и формулирует её сама предметная область, потому что
        # «нет навыка» и «нет допуска к газу» диспетчеру объясняют по-разному.
        candidates = list(workers)
        for constraint in geo.domain.constraints:
            passed = [w for w in candidates if constraint.reject(w, job) is None]
            if not passed:
                result = _unassigned(
                    geo, job, ReasonCode.INCOMPATIBLE, constraint.nobody(job, candidates),
                    constraint=constraint.code,
                )
                return result.model_copy(update={"title": constraint.missing})
            candidates = passed

        blocked = [verdicts[e.id] for e in candidates]
        if all(code is ReasonCode.NO_CAPACITY for code in blocked):
            needs = geo.demand(job.id)
            return _unassigned(
                geo, job, ReasonCode.NO_CAPACITY,
                geo.texts.no_capacity(geo.describe_demand(needs)),
                kinds=sorted(needs),
            )

        if all(verdicts[e.id] is ReasonCode.UNREACHABLE for e in candidates):
            nearest = min(
                candidates,
                key=lambda e: geo.leg(e, geo.start_node(e), geo.node(job.id))[1],
            )
            km, minutes = geo.leg(nearest, geo.start_node(nearest), geo.node(job.id))
            mode_title = geo.domain.travel.title(nearest.mode)
            return _unassigned(
                geo, job, ReasonCode.UNREACHABLE,
                geo.texts.unreachable(job, mode_title, km, minutes),
                nearest_worker=nearest.id, km=round(km, 1), minutes=minutes,
            )

        shifts = sorted({f"{e.available_from}–{e.available_to}" for e in candidates})
        return _unassigned(
            geo, job, ReasonCode.AVAILABILITY, geo.texts.outside_shifts(job, shifts)
        )

    # Совместимость, ресурсы, доступность и расстояние позволяют — значит,
    # не хватило места в расписании.
    return _unassigned(
        geo, job, ReasonCode.NO_SLOT, _capacity_reason(geo, job, capable, routes or [], starts)
    )


def _capacity_reason(
    geo: Geo,
    job: Job,
    capable: list[Worker],
    routes: list[Route],
    starts: dict[str, StartState] | None,
) -> str:
    by_worker = {route.worker_id: route for route in routes}
    head = geo.texts.all_busy(job, len(capable))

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
    """Сколько исполнителей не хватило, чтобы выполнить всё (DESIGN.md §10.3).

    Жадно укладываем неназначенные задания на виртуальных исполнителей,
    которые подходят всему, — каких именно, решает предметная область.
    Постановщик на сессии вопросов и ответов прямо назвал такую формулировку
    желаемой: «нужно ещё плюс N исполнителей».
    """
    pending = [
        u.job_id
        for u in unassigned
        if u.reason_code in (ReasonCode.NO_SLOT, ReasonCode.AVAILABILITY, ReasonCode.UNREACHABLE)
    ]
    if not pending:
        return 0

    template = geo.domain.universal_worker(geo.scenario)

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
