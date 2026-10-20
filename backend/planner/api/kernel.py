"""Ядро в приложении: Runtime из runtime/deployer.json с хранилищем в runtime/kernel, роутер ядра под /api и часы дня."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from functools import lru_cache

from fastapi import APIRouter

from planner.kernel.runtime import commands, http, loader
from planner.kernel.runtime.loader import Registry
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime
from planner.kernel.settings import merge_layers
from planner.paths import DATA_DIR, RUNTIME_DIR

KERNEL_DIR = RUNTIME_DIR / "kernel"
LOG = logging.getLogger(__name__)
MOSCOW = timezone(timedelta(hours=3), "MSK")
REGISTRIES = 16
TICK_S = 10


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
    try:
        built = runtime()
    except Exception:
        LOG.exception("kernel runtime did not start, kernel routes are off")
        return APIRouter()
    runner = commands.operations(built)
    threading.Thread(target=day_clock, args=(built, runner), name="kernel-day-clock", daemon=True).start()
    return http.router(built, runner)


def day_clock(built: Runtime, runner: commands.Operations) -> None:
    """Каждые TICK_S секунд commands.tick: факты и автопересчёт; сбой идёт в журнал, часы идут дальше."""
    since: dict[str, int] = {}
    while True:
        time.sleep(TICK_S)
        try:
            since = commands.tick(built, since, runner)
        except Exception:
            LOG.exception("day clock tick failed")
