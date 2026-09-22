"""Снятие эталонов для рефакторинга (docs/REFACTORING.md §9).

Рефакторинг не имеет права менять числа. Чтобы это было проверяемо, здесь
снимаются эталоны на версии `hackathon-final` и кладутся рядом в `data/`.
Тест `test_golden.py` сравнивает с ними то, что считает текущий код.

Эталоны двух видов:

* **точные** — всё, что считается детерминированно: базовый вариант,
  пересчёт валидатором фиксированного назначения, диагнозы неназначенных,
  карточки объяснений и контрольные суммы матриц движения;
* **коридоры** — оптимизатор с лимитом времени недетерминирован, поэтому
  по нему фиксируются границы: сколько заявок он назначал не меньше,
  сколько инженеров и километров — не больше.

Запуск:

    python -m tests.golden.capture            # точные эталоны, около минуты
    python -m tests.golden.capture --slow     # ещё и коридоры, около десяти минут

Назначение для «фиксированного» эталона снимается один раз солвером и
сохраняется как входные данные: дальше оно уже не пересчитывается, поэтому
эталон не зависит от версии OR-Tools.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
from typing import Any

import numpy as np

from planner.core import baseline as baseline_module
from planner.core import explain as explain_module
from planner.core import metrics as metrics_module
from planner.core import reasons, solver
from planner.core.models import PlanParams
from planner_beeline.models import Transport
from planner.core.validate import Geo, evaluate
from planner.ingest import store as scenario_store

DATA_DIR = Path(__file__).parent / "data"

#: Сколько карточек объяснений сохранять на сценарий. Вся карточка целиком:
#: она собирается из пяти проверок, сравнения с альтернативами и текста
#: «почему этот исполнитель», и всё это переписывается на этапе 2e.
EXPLANATIONS_PER_SCENARIO = 5

#: Бюджет солвера при снятии назначения для точного эталона.
FIXED_ASSIGNMENT_PARAMS = PlanParams(objective="min_workers", time_limit_s=20, seed=42)

#: Параметры прогонов для коридоров (§9).
CORRIDOR_TIME_LIMIT_S = 20
CORRIDOR_RUNS = 3
CORRIDOR_OBJECTIVES = ("min_workers", "min_distance")


def _json(value: Any) -> Any:
    """Pydantic-модели и dataclass'ы — в обычный JSON."""
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if hasattr(value, "to_dict"):
        return value.to_dict()
    if isinstance(value, list):
        return [_json(item) for item in value]
    if isinstance(value, dict):
        return {str(k): _json(v) for k, v in value.items()}
    return value


def write(name: str, payload: dict) -> Path:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = DATA_DIR / f"{name}.json"
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return path


def read(name: str) -> dict:
    path = DATA_DIR / f"{name}.json"
    if not path.is_file():
        raise FileNotFoundError(f"нет эталона {name}: снимите его python -m tests.golden.capture")
    return json.loads(path.read_text(encoding="utf-8"))


def require_offline() -> None:
    """OSRM подменяет расстояния, и эталон станет невоспроизводимым."""
    if os.environ.get("OSRM_URL"):
        raise RuntimeError("снимите OSRM_URL: эталоны снимаются на офлайн-модели движения")


# ------------------------------------------------------------ точные эталоны


def capture_baseline(scenario) -> dict:
    """Базовый вариант по ТЗ §2.3 — полностью детерминированный расчёт."""
    plan = baseline_module.plan(scenario, Geo(scenario))
    return {
        "routes": _json(plan.routes),
        "metrics": _json(plan.metrics),
        "unassigned": _json(plan.unassigned),
    }


def capture_fixed(scenario) -> dict:
    """Пересчёт валидатором назначения, снятого солвером один раз.

    Само назначение сохраняется во входных данных эталона, поэтому тест
    не запускает солвер и не зависит от его версии и от лимита времени.
    """
    geo = Geo(scenario)
    plan = solver.plan(scenario, geo, FIXED_ASSIGNMENT_PARAMS)
    assignment = {route.worker_id: list(route.job_ids) for route in plan.routes}
    return {"assignment": assignment, **replay(scenario, assignment)}


def replay(scenario, assignment: dict[str, list[str]]) -> dict:
    """Что текущий код считает по готовому назначению. Общее место для снятия и сверки."""
    geo = Geo(scenario)
    routes, violations = evaluate(geo, assignment)
    assigned = {stop.job_id for route in routes for stop in route.stops}
    unassigned_ids = [o.id for o in scenario.jobs if o.id not in assigned]
    unassigned = reasons.diagnose_all(geo, unassigned_ids, routes)
    metrics = metrics_module.compute(
        scenario, routes, unassigned, reasons.extra_workers_needed(geo, unassigned)
    )

    from planner.core.models import Plan

    plan = Plan(id="golden", scenario_id=scenario.id, routes=routes, unassigned=unassigned)
    plan.metrics = metrics
    explanations = {
        job_id: _json(explain_module.explain_job(geo, plan, job_id))
        for job_id in sorted(assigned)[:EXPLANATIONS_PER_SCENARIO]
    }

    return {
        "violations": _json(violations),
        "routes": _json(routes),
        "metrics": _json(metrics),
        "unassigned": _json(unassigned),
        "explanations": explanations,
        "plan_explanation": explain_module.explain_plan(geo, plan),
        "route_explanations": {
            route.worker_id: explain_module.explain_route(geo, route)
            for route in routes
            if route.stops
        },
    }


def capture_travel(scenario) -> dict:
    """Контрольные суммы матриц: расстояния и времена по каждому транспорту."""
    geo = Geo(scenario)
    digests = {"model": geo.travel.name, "size": geo.travel.size}
    distance = np.rint(geo.travel.distance_m()).astype(np.int64)
    digests["distance_m"] = hashlib.sha256(distance.tobytes()).hexdigest()
    for transport in Transport:
        matrix = geo.travel.time_min(transport)
        digests[f"time_min:{transport.value}"] = hashlib.sha256(matrix.tobytes()).hexdigest()
    return digests


# ---------------------------------------------------------------- коридоры


def capture_corridor(scenario) -> dict:
    """Границы, в которых оптимизатор работал на исходной версии."""
    result: dict[str, dict[str, float]] = {}
    for objective in CORRIDOR_OBJECTIVES:
        runs = []
        for attempt in range(CORRIDOR_RUNS):
            params = PlanParams(
                objective=objective, time_limit_s=CORRIDOR_TIME_LIMIT_S, seed=42 + attempt
            )
            plan = solver.plan(scenario, Geo(scenario), params)
            runs.append(plan.metrics)
        result[objective] = {
            "assigned_min": min(m.assigned for m in runs),
            "workers_used_max": max(m.workers_used for m in runs),
            "distance_total_km_max": round(max(m.distance_total_km for m in runs), 2),
            "runs": [
                {
                    "assigned": m.assigned,
                    "workers_used": m.workers_used,
                    "distance_total_km": m.distance_total_km,
                }
                for m in runs
            ],
        }
    return result


# -------------------------------------------------------------------- вход


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="снятие эталонов для рефакторинга")
    parser.add_argument("--slow", action="store_true", help="снять ещё и коридоры оптимизатора")
    parser.add_argument("--scenario", default="all")
    args = parser.parse_args(argv)

    require_offline()
    scenarios = scenario_store.load_all()
    if args.scenario != "all":
        scenarios = [s for s in scenarios if s.id == args.scenario]
    if not scenarios:
        print("сценарии не найдены: соберите их python -m planner.cli build")
        return 1

    for scenario in scenarios:
        print(f"{scenario.id}: базовый вариант…", flush=True)
        write(f"baseline_{scenario.id}", capture_baseline(scenario))

        print(f"{scenario.id}: назначение и пересчёт…", flush=True)
        write(f"fixed_{scenario.id}", capture_fixed(scenario))

        print(f"{scenario.id}: матрицы движения…", flush=True)
        write(f"travel_{scenario.id}", capture_travel(scenario))

    if args.slow:
        corridors = {}
        for scenario in scenarios:
            print(f"{scenario.id}: коридоры оптимизатора…", flush=True)
            corridors[scenario.id] = capture_corridor(scenario)
        write("corridors", corridors)

    print(f"готово: {DATA_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
