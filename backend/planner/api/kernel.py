"""Ядро в приложении: Runtime из runtime/deployer.json с хранилищем в runtime/kernel, роутер ядра под /api и часы дня."""

from __future__ import annotations

import logging
import threading
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from functools import lru_cache

from fastapi import APIRouter

from planner.kernel.runtime import commands, http, loader
from planner.kernel.changes import Block, Committed, Conflict
from planner.kernel.api import FILE_NAME
from planner.core.models import Scenario
from planner.kernel.records import Day
from planner.kernel.runtime.day import ensure_baseline
from planner.kernel.runtime.loader import Registry
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime
from planner.kernel.settings import merge_layers
from planner.paths import DATA_DIR, RUNTIME_DIR
from planner.warm_shapes import prefetch

KERNEL_DIR = RUNTIME_DIR / "kernel"
LOG = logging.getLogger(__name__)
MOSCOW = timezone(timedelta(hours=3), "MSK")
REGISTRIES = 16
TICK_S = 10
ACTIVE: Runtime | None = None


def runtime() -> Runtime:
    """Слой деплойера, реестр с кэшем на REGISTRIES наборов, хранилище runtime/kernel/store и часы по Москве."""
    deployer = loader.deployer_layer()

    @lru_cache(maxsize=REGISTRIES)
    def loaded(plugins: tuple[str, ...]) -> Registry:
        return loader.load(plugins, deployer, DATA_DIR, KERNEL_DIR / "cache")

    def registry(plugins: Sequence[str]) -> Registry:
        return loaded(tuple(dict.fromkeys(plugins)))

    store = open_store(KERNEL_DIR / "store", registry(merge_layers((deployer,)).plugins).record_types())
    return Runtime(store=store, registry=registry, deployer=deployer, clock=now)


def now() -> str:
    """Московское время ISO для журнала, уведомлений и часов дня, в какой бы зоне ни шёл сервер."""
    return datetime.now(MOSCOW).isoformat()


def router() -> APIRouter:
    """Роутер ядра над runtime() и поток часов дня; ядро не поднялось: пустой роутер и запись в журнал."""
    global ACTIVE
    try:
        built = runtime()
        bootstrap(built)
        built = replace(built, on_plan_commit=prefetch)
    except Exception:
        LOG.exception("kernel runtime did not start, kernel routes are off")
        return APIRouter()
    ACTIVE = built
    runner = commands.operations(built)
    stopped = threading.Event()
    clock = threading.Thread(target=day_clock, args=(built, runner, stopped), name="kernel-day-clock", daemon=True)
    clock.start()
    routes = http.router(built, runner)

    def close() -> None:
        stopped.set()
        clock.join()
        built.store.close()

    routes.add_event_handler("shutdown", close)
    return routes


def bootstrap(built: Runtime) -> None:
    """Сохранённые сценарии становятся днями с одним базовым планом; существующие дни сохраняют свои данные."""
    from planner.plugins.data_beeline.scenario import ScenarioIn

    for path in sorted((DATA_DIR / "scenarios").glob("*.json")):
        try:
            scenario = ScenarioIn.model_validate_json(path.read_bytes())
            if built.store.records(scenario.id).get(Day, scenario.id) is None:
                imported = commands.import_day(built, scenario.id, path.stem, path.read_bytes())
                if not isinstance(imported, Committed):
                    raise RuntimeError(imported)
        except Exception:
            LOG.exception("kernel scenario bootstrap failed: %s", path)
    for today in built.store.days():
        try:
            baseline = ensure_baseline(built, today.id)
            if isinstance(baseline, (Block, Conflict)):
                raise RuntimeError(baseline)
        except Exception:
            LOG.exception("kernel baseline bootstrap failed: %s", today.id)


def import_scenario(scenario: Scenario) -> None:
    """Сценарий старого API сразу появляется в работающем ядре с базовым черновиком."""
    from planner.plugins.data_beeline.scenario import ScenarioIn

    ScenarioIn.model_validate_json(scenario.model_dump_json())
    if not FILE_NAME.fullmatch(scenario.id):
        raise ValueError("Некорректный номер сценария.")
    if ACTIVE is None:
        return
    imported = commands.import_day(ACTIVE, scenario.id, f"{scenario.id}.json", scenario.model_dump_json().encode())
    if not isinstance(imported, Committed):
        raise RuntimeError(imported)


def day_clock(built: Runtime, runner: commands.Operations, stopped: threading.Event) -> None:
    """Каждые TICK_S секунд commands.tick: факты и автопересчёт; сбой идёт в журнал, часы идут дальше."""
    since: dict[str, int] = {}
    while not stopped.wait(TICK_S):
        try:
            since = commands.tick(built, since, runner)
        except Exception:
            LOG.exception("day clock tick failed")
