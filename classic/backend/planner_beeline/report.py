"""Маршрут строками для командной строки — на языке билайна.

В строке — навык и район заявки: диспетчеру, читающему вывод в терминале,
этого достаточно, чтобы узнать заявку без карты.
"""

from __future__ import annotations

from planner.core.models import Job, Route
from planner_beeline.models import PRIORITY_RU, SKILL_RU
from planner.core.validate import Geo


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
