"""Командная строка сервиса.

    python -m planner.cli plan --region demo --time-limit 20 --verbose
    python -m planner.cli show --region vostok
    python -m planner.cli calibrate
    python -m planner.cli serve
    python -m planner.cli domains

Это общие команды ядра. Команды предметных областей — сборка сценариев
из выгрузки, геокодирование, генерация справочника исполнителей — добавляют
плагины через хук `register_cli`; у билайна это build, geocode, engineers,
demo и control.
"""

from __future__ import annotations

import argparse
import collections
import sys

from planner.core import registry
from planner.core import texts as texts_module
from planner.infra import scenario_store as store
from planner.infra.paths import ensure_dirs


def _scenario_ids(region: str) -> list[str]:
    if region == "all":
        return [scenario.id for scenario in store.load_all()]
    return [region]


def cmd_show(args: argparse.Namespace) -> int:
    for scenario_id in _scenario_ids(args.region):
        scenario = store.load(scenario_id)
        domain = registry.resolve(scenario)
        vocabulary = texts_module.for_domain(domain).vocabulary
        print(f"\n=== {scenario.name} ({scenario.id}), {scenario.date} ===")
        print(f"{vocabulary.base}: {scenario.base.address}")
        print(
            f"{vocabulary.job.gen_pl}: {len(scenario.jobs)}, "
            f"{vocabulary.worker.gen_pl}: {len(scenario.workers)}"
        )

        describe = getattr(domain, "describe", None)
        for line in describe(scenario) if describe else []:
            print(line)

        by_window = collections.Counter(f"{o.window_start}–{o.window_end}" for o in scenario.jobs)
        by_duration = collections.Counter(o.service_min for o in scenario.jobs)
        no_coords = sum(1 for o in scenario.jobs if not o.has_coords)
        print("длительности:", dict(sorted(by_duration.items())))
        print("окна:       ", dict(sorted(by_window.items())))
        print("районов:    ", len({o.district for o in scenario.jobs}))
        print("без координат:", no_coords)
        if scenario.events:
            print(f"заготовок событий: {len(scenario.events)}")
    return 0


def cmd_plan(args: argparse.Namespace) -> int:
    from planner.core import baseline, explain, metrics, solver
    from planner.core.models import PlanParams
    from planner.core.validate import Geo

    for scenario_id in _scenario_ids(args.region):
        try:
            scenario = store.load(scenario_id)
        except FileNotFoundError:
            continue
        geo = Geo(scenario)
        if not scenario.workers:
            print(f"{scenario_id}: нет {geo.texts.worker.gen_pl}")
            continue

        params = PlanParams(objective=args.objective, time_limit_s=args.time_limit)
        plan = solver.plan(scenario, geo, params)
        explain.attach(geo, plan)
        base = baseline.plan(scenario, geo)

        print(f"\n=== {scenario.name} ===")
        print(metrics.comparison_table(plan.metrics, base.metrics, geo.texts))
        print(f"\n{plan.plan_explanation}")
        if args.verbose:
            route_lines = getattr(geo.domain, "route_lines", None) or _route_lines
            for route in plan.routes:
                if route.stops:
                    print("\n" + plan.route_explanations[route.worker_id])
                    for line in route_lines(geo, route):
                        print("   " + line)
            if plan.unassigned:
                print("\nНе назначены:")
                for item in plan.unassigned:
                    print(f"   {item.job_id}: {item.reason}")
    return 0


def _route_lines(geo, route) -> list[str]:
    """Маршрут строками «куда и во сколько» — если область не задала свои."""
    return [
        f"{stop.seq:>2}. {stop.start}–{stop.finish}  {stop.job_id:<8} "
        f"{geo.jobs[stop.job_id].district:<26} {geo.jobs[stop.job_id].address}"
        for stop in route.stops
    ]


def cmd_calibrate(args: argparse.Namespace) -> int:
    """Сверяет офлайн-модель расстояний с реальной дорожной сетью (OSRM).

    Результат — таблица коэффициентов извилистости по диапазонам длины.
    Именно по ней подобраны значения DETOUR_CALIBRATION в core/travel.py,
    и именно этой командой их можно перепроверить.
    """
    import numpy as np

    from planner.core.travel import OsrmTravel, TravelModel, _haversine_matrix

    pairs: list[tuple[float, float, float]] = []
    for scenario_id in _scenario_ids(args.region):
        scenario = store.load(scenario_id)
        points = [o.coords for o in scenario.jobs] + [scenario.base.coords]
        if len(points) > OsrmTravel.MAX_POINTS:
            points = points[: OsrmTravel.MAX_POINTS]
        policy = registry.resolve(scenario).travel
        road_model = OsrmTravel(points, policy, args.osrm)
        if not road_model.connected:
            print(f"{scenario.name}: OSRM недоступен ({'; '.join(road_model.errors[:1])})")
            continue
        straight = _haversine_matrix(points)
        offline = TravelModel(points, policy)
        for i in range(len(points)):
            for j in range(len(points)):
                if i != j and straight[i, j] > 0.2:
                    pairs.append(
                        (straight[i, j], road_model.distance_km(i, j), offline.distance_km(i, j))
                    )
        print(f"{scenario.name:<12} точек {len(points):>3}")

    if not pairs:
        print("нет данных для калибровки")
        return 1

    data = np.array(pairs)
    straight, road, offline = data[:, 0], data[:, 1], data[:, 2]
    print()
    print(f"пар точек: {len(data)}")
    print()
    print(f"{'диапазон, км':<16}{'пар':>7}{'дорога/прямая':>16}{'ошибка модели':>16}")
    for low, high in ((0.2, 1), (1, 3), (3, 10), (10, 30), (30, 500)):
        mask = (straight >= low) & (straight < high)
        if not mask.any():
            continue
        factor = float(np.median(road[mask] / straight[mask]))
        error = float(np.median(np.abs(offline[mask] - road[mask]) / road[mask]) * 100)
        print(f"{f'{low}–{high}':<16}{int(mask.sum()):>7}{factor:>16.2f}{error:>15.1f}%")
    total_error = float(np.median(np.abs(offline - road) / road) * 100)
    print()
    print(f"медианная ошибка офлайн-модели против дорожной сети: {total_error:.1f}%")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    ensure_dirs()
    uvicorn.run("planner.api.app:app", host=args.host, port=args.port, reload=args.reload)
    return 0


def cmd_domains(args: argparse.Namespace) -> int:
    """Какие предметные области нашло ядро и сколько у каждой сценариев."""
    by_domain = collections.Counter(s.domain for s in store.load_all())
    for domain_id, domain in sorted(registry.all_domains().items()):
        print(f"{domain_id:<12} {domain.title}  (сценариев: {by_domain.get(domain_id, 0)})")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Разбор аргументов: команды ядра и команды всех найденных предметных областей."""
    parser = argparse.ArgumentParser(prog="planner", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    show = sub.add_parser("show", help="сводка по собранному сценарию")
    show.add_argument("--region", default="all", help="идентификатор сценария или all")
    show.set_defaults(func=cmd_show)

    plan_cmd = sub.add_parser("plan", help="построить план и сравнить с базовым вариантом")
    plan_cmd.add_argument("--region", default="demo", help="идентификатор сценария или all")
    plan_cmd.add_argument("--objective", default="auto",
                          choices=["auto", "min_workers", "min_distance"])
    plan_cmd.add_argument("--time-limit", type=int, default=15, dest="time_limit")
    plan_cmd.add_argument("--verbose", action="store_true", help="печатать маршруты и отказы")
    plan_cmd.set_defaults(func=cmd_plan)

    calibrate = sub.add_parser(
        "calibrate", help="сверить модель расстояний с реальной дорожной сетью"
    )
    calibrate.add_argument("--region", default="all", help="идентификатор сценария или all")
    calibrate.add_argument("--osrm", default="https://router.project-osrm.org")
    calibrate.set_defaults(func=cmd_calibrate)

    serve = sub.add_parser("serve", help="запустить веб-сервис")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--reload", action="store_true")
    serve.set_defaults(func=cmd_serve)

    domains = sub.add_parser("domains", help="предметные области, которые нашло ядро")
    domains.set_defaults(func=cmd_domains)

    for domain in registry.all_domains().values():
        register = getattr(domain, "register_cli", None)
        if register is not None:
            register(sub)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
