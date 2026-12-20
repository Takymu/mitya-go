"""Команды билайна для `python -m planner.cli`.

Ядро знает только общие команды — plan, show, calibrate, serve, domains.
Сборка сценариев из выгрузки, геокодирование, генерация справочника
инженеров, демо-набор и сопоставление с фактом — дело предметной области;
плагин добавляет их через хук `register_cli`.
"""

from __future__ import annotations

import argparse
import collections

from planner.infra import scenario_store as store
from planner.infra.paths import CACHE_DIR, ensure_dirs
from planner_beeline import equipment
from planner_beeline import ingest as beeline
from planner_beeline.paths import CONFIG_DIR, RAW_DIR


def _specs(region: str) -> list[beeline.RegionSpec]:
    if region == "all":
        return list(beeline.REGIONS)
    if region not in beeline.REGION_BY_ID:
        raise SystemExit(
            f"неизвестный регион {region!r}; доступны: all, "
            + ", ".join(beeline.REGION_BY_ID)
        )
    return [beeline.REGION_BY_ID[region]]


def cmd_build(args: argparse.Namespace) -> int:
    ensure_dirs()
    for spec in _specs(args.region):
        synthetic, control = beeline.find_region_files(spec, RAW_DIR)
        scenario = beeline.load_region(synthetic, control, spec=spec)
        equipment.populate(scenario)
        path = store.save(scenario)
        brigades = beeline.control_brigades(scenario)
        cancelled = beeline.cancelled_jobs(scenario)
        needs_equipment = sum(1 for o in scenario.jobs if o.attributes.get("equipment"))
        print(
            f"{scenario.name:<12} заявок {len(scenario.jobs):>3}"
            f"  бригад в контроле {len(brigades):>2}"
            f"  отменённых {len(cancelled):>2}"
            f"  дата {scenario.date}"
            f"  -> {path.relative_to(path.parents[3])}"
        )
        print(f"{'':<12} офис: {scenario.base.address}")
        print(f"{'':<12} заявок с оборудованием: {needs_equipment}; {equipment.summary(scenario)}")
    return 0


def cmd_engineers(args: argparse.Namespace) -> int:
    from planner_beeline import workforce as gen

    ensure_dirs()
    for spec in _specs(args.region):
        scenario = store.load(spec.id)
        gen.populate(scenario, seed=args.seed)
        store.save(scenario)
        required = sum(1 for o in scenario.jobs if o.required_transport is not None)
        print(f"{scenario.name:<12} инженеров {len(scenario.workers):>2}  seed {scenario.meta.generator_seed}")
        print(f"{'':<12} {gen.summary(scenario.workers)}")
        print(f"{'':<12} заявок с требуемым транспортом: {required}")
        if args.verbose:
            for e in scenario.workers:
                print(
                    f"{'':<14} {e.id} {e.mode:<7} {e.available_from}–{e.available_to} "
                    f"[{', '.join(s.value for s in e.skills)}]"
                )
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    from planner_beeline import demo

    ensure_dirs()
    print(f"подбираем демо-набор на основе региона «{args.base}»…")
    scenario, report = demo.build(args.base, verbose=args.verbose)
    path = store.save(scenario)

    print(f"\n{scenario.name}: {len(scenario.jobs)} заявок, {len(scenario.workers)} инженеров")
    for requirement in report:
        mark = "+" if requirement.ok else "-"
        print(f"  [{mark}] {requirement.title}" + (f" — {requirement.detail}" if requirement.detail else ""))
    print("\n  события для демонстрации:")
    for event in scenario.events:
        target = getattr(event, "job_id", None) or getattr(event, "worker_id", None)
        if target is None:
            target = event.job.id
        print(f"    {event.time}  {event.type:<22} {target}")
    print(f"\n  -> {path}")
    return 0


def cmd_geocode(args: argparse.Namespace) -> int:
    from planner.infra import geocode

    ensure_dirs()
    specs = _specs(args.region)
    scenarios = [store.load(spec.id) for spec in specs]

    providers = geocode.Providers()
    keys = [name for name, key in
            (("DaData", providers.dadata_key), ("Яндекс", providers.yandex_key)) if key]
    print(f"ключи: {', '.join(keys) if keys else 'нет (работаем на Nominatim/Photon)'}")

    districts = geocode.Districts(CONFIG_DIR / "districts.csv")
    cache = geocode.Cache()
    overrides = geocode.load_overrides(CONFIG_DIR / "geocode_overrides.csv")

    print("центроиды районов…", end=" ", flush=True)
    names = geocode.resolve_districts(scenarios, providers, districts)
    districts.save(names)
    print(f"{len(districts.points)} шт.")

    lines: list[str] = ["# Отчёт геокодирования", ""]
    totals: collections.Counter[str] = collections.Counter()
    for scenario in scenarios:
        print(f"\n{scenario.name}: {len(scenario.jobs)} заявок")
        report = geocode.apply_to_scenario(
            scenario, providers, districts, cache, overrides,
            progress=(print if args.verbose else None),
        )
        cache.save()
        store.save(scenario)

        lines.append(f"## {scenario.name} ({scenario.id})")
        lines.append("")
        lines.append(f"офис: {scenario.base.address} -> {scenario.base.lat:.5f}, {scenario.base.lon:.5f}")
        lines.append("")
        lines.append("| заявка | адрес | качество | провайдер | координаты |")
        lines.append("|---|---|---|---|---|")
        counts: collections.Counter[str] = collections.Counter()
        for job, result, log in report:
            counts[result.quality.value] += 1
            totals[result.quality.value] += 1
            lines.append(
                f"| {job.id} | {job.address} | {result.quality.value} | "
                f"{result.provider} | {result.lat:.5f}, {result.lon:.5f} |"
            )
            for entry in log:
                lines.append(f"| | ↳ {entry} | | | |")
        lines.append("")
        print("  итог:", dict(counts))

    if providers.errors:
        lines += ["## Ошибки провайдеров", ""] + [f"- {e}" for e in providers.errors[:50]] + [""]
    report_path = CACHE_DIR / "geocode_report.md"
    report_path.write_text("\n".join(lines), encoding="utf-8")

    total = sum(totals.values())
    exact_share = 100.0 * (totals["exact"] + totals["manual"]) / total if total else 0.0
    print(f"\nвсего {total} адресов: {dict(totals)}; точных {exact_share:.1f}%")
    print(f"отчёт: {report_path}")
    return 0


def cmd_control(args: argparse.Namespace) -> int:
    from planner.core import solver
    from planner.core.models import PlanParams
    from planner.core.validate import Geo
    from planner_beeline import reference as control

    for spec in _specs(args.region):
        scenario = store.load(spec.id)
        if not control.has_control(scenario):
            print(f"{scenario.name}: контрольного распределения нет")
            continue
        reference = control.build(scenario)
        geo = Geo(scenario)
        ours = solver.plan(scenario, geo, PlanParams(time_limit_s=args.time_limit))

        print(f"\n=== {scenario.name} ===")
        print(" ", reference.summary())
        print(f"  покрыто контролем: {reference.covered_jobs} из {len(scenario.jobs)} заявок")
        print()
        print(f"  {'показатель':<30}{'наш план':>12}{'факт':>12}")
        print("  " + "-" * 54)
        for title, mine, fact in control.comparison_rows(ours.metrics, reference.metrics):
            print(f"  {title:<30}{mine:>12.1f}{fact:>12.1f}")
        print(f"  {'визитов начато позже окна':<30}{0:>12}{reference.late_starts:>12}")
    return 0


def register(sub) -> None:
    """Добавляет команды билайна к общему разбору аргументов."""
    build = sub.add_parser("build", help="собрать сценарии из выгрузки билайна")
    build.add_argument("--region", default="all")
    build.set_defaults(func=cmd_build)

    geocode_cmd = sub.add_parser("geocode", help="проставить координаты заявкам и офисам")
    geocode_cmd.add_argument("--region", default="all")
    geocode_cmd.add_argument("--verbose", action="store_true", help="печатать каждый адрес")
    geocode_cmd.set_defaults(func=cmd_geocode)

    engineers_cmd = sub.add_parser("engineers", help="сгенерировать справочник инженеров")
    engineers_cmd.add_argument("--region", default="all")
    engineers_cmd.add_argument("--seed", type=int, default=42)
    engineers_cmd.add_argument("--verbose", action="store_true")
    engineers_cmd.set_defaults(func=cmd_engineers)

    demo_cmd = sub.add_parser("demo", help="собрать демонстрационный сценарий с событиями")
    demo_cmd.add_argument("--base", default="vostok", help="регион-основа")
    demo_cmd.add_argument("--verbose", action="store_true")
    demo_cmd.set_defaults(func=cmd_demo)

    control_cmd = sub.add_parser(
        "control", help="справочное сравнение с фактическим ручным распределением"
    )
    control_cmd.add_argument("--region", default="all")
    control_cmd.add_argument("--time-limit", type=int, default=15, dest="time_limit")
    control_cmd.set_defaults(func=cmd_control)


def describe(scenario) -> list[str]:
    """Строки сводки по сценарию для `planner.cli show` — на языке билайна."""
    by_skill = collections.Counter(o.skill.value for o in scenario.jobs)
    by_priority = collections.Counter(o.priority.value for o in scenario.jobs)
    return [
        f"навыки:      {dict(by_skill)}",
        f"приоритеты:  {dict(by_priority)}",
    ]
