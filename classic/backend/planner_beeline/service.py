"""Возможности билайна сверх ядра (docs/REFACTORING.md §3.8).

Ядро спрашивает их через необязательные хуки плагина: есть хук — пользуется,
нет — обходится без него, а интерфейс не показывает соответствующий блок.

* `reference` — справочное сопоставление с фактическим ручным распределением
  из контрольного файла выгрузки;
* `min_workers`, `resize_workers` — число бригад на смене (эксперты, п.12);
* `export` — результат в терминах ТЗ §2.4.2;
* `import_upload` — сценарий из CSV в формате выгрузки билайна.

Ошибки, которые надо показать пользователю, хуки сообщают через ValueError
с понятным текстом: ядро превращает их в ответ 422.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from planner.core.models import Plan, Scenario

#: Участки выгрузки. У демо-набора нет своей записи в engineers.yaml —
#: он собран из Востока и берёт его настройки.
REGIONS = ("vostok", "yugo-vostok", "yugocentr")


def config_region(scenario_id: str) -> str:
    return scenario_id if scenario_id in REGIONS else "vostok"


def reference(scenario: Scenario, plan: Plan) -> dict | None:
    """Как эти же заявки распределили вручную. Строго справочно, в оптимизации не участвует."""
    from planner_beeline import reference as control

    if not control.has_control(scenario):
        return None
    fact = control.build(scenario)
    return {
        "summary": fact.summary(),
        "brigades": len(fact.brigades),
        "covered_jobs": fact.covered_jobs,
        "late_starts": fact.late_starts,
        "rows": [
            {"title": title, "ours": ours, "control": actual}
            for title, ours, actual in control.comparison_rows(plan.metrics, fact.metrics)
        ],
    }


def min_workers(scenario: Scenario) -> int:
    from planner_beeline import workforce

    return workforce.min_count(workforce.load_config(config_region(scenario.id)))


def resize_workers(scenario: Scenario, count: int) -> Scenario:
    """Состав пересобирается генератором, а не обрезается (эксперты, п.12)."""
    from planner_beeline import workforce

    try:
        return workforce.resize(scenario, count, region_id=config_region(scenario.id))
    except workforce.InvariantError as exc:
        raise ValueError(str(exc)) from None


def export(plan: Plan, geo, baseline: Plan | None) -> dict:
    """Результат в терминах ТЗ §2.4.2."""
    from planner.core import metrics as metrics_module
    from planner_beeline.models import TRANSPORT_RU

    scenario = geo.scenario
    return {
        "сценарий": scenario.name,
        "дата": scenario.date,
        "исполнители": [
            {
                "исполнитель": geo.workers[route.worker_id].name,
                "транспорт": TRANSPORT_RU[geo.workers[route.worker_id].mode],
                "смена": f"{geo.workers[route.worker_id].available_from}–"
                f"{geo.workers[route.worker_id].available_to}",
                "пробег_км": route.distance_km,
                "заявки": [
                    {
                        "заявка": stop.job_id,
                        "адрес": geo.jobs[stop.job_id].address,
                        "окно": f"{geo.jobs[stop.job_id].window_start}–"
                        f"{geo.jobs[stop.job_id].window_end}",
                        "прибытие": stop.arrival,
                        "начало_работ": stop.start,
                        "окончание": stop.finish,
                        "пробег_км": stop.travel_km,
                    }
                    for stop in route.stops
                ],
            }
            for route in plan.routes
            if route.stops
        ],
        "не_назначены": [
            {
                "заявка": u.job_id,
                "адрес": geo.jobs[u.job_id].address if u.job_id in geo.jobs else "",
                "причина": u.reason,
            }
            for u in plan.unassigned
        ],
        "итого": {
            "задействовано_исполнителей": plan.metrics.workers_used,
            "пробег_по_исполнителям_км": plan.metrics.distance_by_worker,
            "суммарный_пробег_км": plan.metrics.distance_total_km,
            "назначено_заявок": plan.metrics.assigned,
            "не_назначено_заявок": plan.metrics.unassigned,
        },
        "сравнение_с_базовым_вариантом": (
            [
                {
                    "показатель": row.title,
                    "наш_план": row.ours,
                    "базовый": row.baseline,
                    "разница": row.delta,
                }
                for row in metrics_module.compare(plan.metrics, baseline.metrics, geo.texts)
            ]
            if baseline
            else []
        ),
        "объяснение": plan.plan_explanation,
    }


def import_upload(
    synthetic: bytes,
    name: str,
    control: bytes | None = None,
    control_name: str | None = None,
    seed: int = 42,
) -> Scenario:
    """CSV в формате выгрузки билайна → сценарий с координатами и инженерами."""
    from planner.infra import geocode
    from planner_beeline import ingest, workforce
    from planner_beeline.paths import CONFIG_DIR

    with tempfile.TemporaryDirectory() as tmp:
        synthetic_path = Path(tmp) / name
        synthetic_path.write_bytes(synthetic)
        control_path = None
        if control is not None:
            control_path = Path(tmp) / (control_name or "control.csv")
            control_path.write_bytes(control)
        try:
            scenario = ingest.load_region(synthetic_path, control_path)
        except ingest.IngestError as exc:
            raise ValueError(f"Не удалось прочитать выгрузку: {exc}") from None

    providers = geocode.Providers()
    districts = geocode.Districts(CONFIG_DIR / "districts.csv")
    cache = geocode.Cache()
    try:
        geocode.apply_to_scenario(scenario, providers, districts, cache)
        cache.save()
    except Exception as exc:
        raise ValueError(
            "Не удалось определить координаты адресов: "
            f"{exc}. Проверьте формат файла или соберите сценарий командой "
            "python -m planner.cli build && python -m planner.cli geocode."
        ) from None

    workforce.populate(scenario, seed=seed, region_id=config_region(scenario.id))
    return scenario
