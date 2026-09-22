"""Заготовки событий билайна: авария, поступившая в течение дня.

Ядро принимает новое задание как есть и не решает за предметную область,
срочное оно или нет. Авария у билайна — заявка типа «Глобальная проблема»
с описанием «Авария»: по справочнику нормативов это первый ярус очерёдности
и приоритет «срочная» (docs/DATA.md).
"""

from __future__ import annotations

from planner.core.models import GeocodeQuality, Job, Scenario
from planner_beeline.models import BeelineJob, Priority


def make_incident(
    scenario: Scenario,
    address: str,
    lat: float,
    lon: float,
    skill,
    window: tuple[str, str],
    service_min: int,
    district: str = "",
    job_id: str | None = None,
) -> Job:
    """Заготовка аварийной заявки — для демо-набора и тестов."""
    existing = {o.id for o in scenario.jobs}
    index = len(scenario.jobs) + 1
    candidate = job_id or f"SOS-{index:03d}"
    while candidate in existing:
        index += 1
        candidate = f"SOS-{index:03d}"

    return BeelineJob(
        id=candidate,
        address=address,
        district=district,
        lat=lat,
        lon=lon,
        geocode_quality=GeocodeQuality.MANUAL,
        skill=skill,
        work_type="Глобальная проблема",
        description="Авария",
        service_min=service_min,
        window_start=window[0],
        window_end=window[1],
        priority=Priority.URGENT,
    )
