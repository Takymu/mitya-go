"""Предзагрузка дорожной геометрии встроенных дней и новых планов."""

from __future__ import annotations

import logging
import shutil
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from queue import Full, Queue
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

from planner.kernel.changes import Block, Committed, Conflict
from planner.kernel.records import Plan
from planner.kernel.runtime import commands, day, loader
from planner.kernel.runtime.read import paths
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime
from planner.kernel.settings import Layer, VariantParams, merge_layers
from planner.kernel.views import PathsArgs, PathsView
from planner.paths import DATA_DIR
from planner.plugins.data_beeline.systems import builtin_files

LOG = logging.getLogger(__name__)
OBJECTIVES = ("min_engineers", "min_distance", "balanced")
PREFETCH_WORKERS = 3
PREFETCH_PENDING = 128
_queue: Queue[tuple[Runtime, Plan, str]] = Queue(maxsize=PREFETCH_PENDING)
_started = False
_start_lock = threading.Lock()


def prefetch(runtime: Runtime, plan: Plan) -> None:
    global _started
    with _start_lock:
        if not _started:
            for index in range(PREFETCH_WORKERS):
                threading.Thread(
                    target=_prefetch_worker, name=f"route-prefetch-{index}", daemon=True
                ).start()
            _started = True
    for engineer_id, orders in plan.routes.items():
        if not orders:
            continue
        try:
            _queue.put_nowait((runtime, plan, engineer_id))
        except Full:
            LOG.warning(
                "предзагрузка дорог пропущена: очередь заполнена, план %s", plan.id
            )
            break


def _prefetch_worker() -> None:
    while True:
        runtime, plan, engineer_id = _queue.get()
        try:
            _paths(runtime, plan, engineer_id)
        except Exception:
            LOG.exception("предзагрузка дорог не завершена для плана %s", plan.id)
        finally:
            _queue.task_done()


def _paths(runtime: Runtime, plan: Plan, engineer_id: str) -> PathsView:
    args = PathsArgs(day_id=plan.day_id, plan_id=plan.id, engineer_ids=(engineer_id,))
    result = paths.read(runtime, day.KERNEL_ACTOR, args)
    if isinstance(result, commands.Rejected):
        raise RuntimeError(result.reasons[0].key)
    return result


def _trace(runtime: Runtime, plan: Plan) -> tuple[int, int]:
    engineers = [engineer_id for engineer_id, orders in plan.routes.items() if orders]
    with ThreadPoolExecutor(max_workers=PREFETCH_WORKERS) as pool:
        results = pool.map(
            lambda engineer_id: _paths(runtime, plan, engineer_id), engineers
        )
        legs = missing = 0
        for result in results:
            legs += sum(len(lines) for lines in result.legs.values())
            missing += sum(sum(flags) for flags in result.estimated.values())
    return legs, missing


def default_variants(runtime: Runtime, time_limit_s: int) -> tuple[VariantParams, ...]:
    base = day.params_for(runtime, ())
    if isinstance(base, Block):
        raise RuntimeError(base.reason.key)
    base = commands.in_set(base)
    result = []
    for objective in OBJECTIVES:
        plugins = [
            plugin
            for plugin in base.plugins
            if plugin not in ("lunch-break", "duration-variable")
        ]
        for plugin, enabled in (
            ("load-balance", objective == "balanced"),
            ("fleet-size", objective == "min_engineers"),
        ):
            if enabled and plugin not in plugins:
                plugins.append(plugin)
            if not enabled and plugin in plugins:
                plugins.remove(plugin)
        settings = {name: dict(values) for name, values in base.settings.items()}
        settings.setdefault("kernel", {}).update(
            time_limit_s=time_limit_s,
            no_improve_s=min(time_limit_s, max(6, time_limit_s // 3)),
        )
        if "rating" in plugins:
            settings.setdefault("rating", {})["priority"] = False
        if objective == "min_engineers":
            settings.setdefault("fleet-size", {}).update(
                min_engineers=True, engineers=None
            )
        params = day.params_for(
            runtime, (Layer(name="plan", plugins=tuple(plugins), settings=settings),)
        )
        if isinstance(params, Block):
            raise RuntimeError(params.reason.key)
        result.append(commands.in_set(params))
    return tuple(result)


def _runtime(root: Path) -> Runtime:
    deployer = loader.deployer_layer()

    @lru_cache(maxsize=16)
    def registry(plugins: tuple[str, ...]) -> loader.Registry:
        return loader.load(plugins, deployer, DATA_DIR, root / "cache")

    store = open_store(
        root / "store", registry(merge_layers((deployer,)).plugins).record_types()
    )
    return Runtime(
        store,
        registry,
        deployer,
        lambda: datetime.now(ZoneInfo("Europe/Moscow")).isoformat(),
    )


def _plans(
    runtime: Runtime, name: str, source: Path, time_limit_s: int
) -> tuple[Plan, ...]:
    imported = commands.import_day(runtime, name, source.name, source.read_bytes())
    if not isinstance(imported, Committed):
        raise RuntimeError(str(imported))
    base = day.ensure_baseline(runtime, name)
    if not isinstance(base, Plan):
        raise RuntimeError(str(base))
    params = default_variants(runtime, time_limit_s)
    request = day.PlanRequest(
        day_id=name, actor=day.KERNEL_ACTOR, params=params[0], at_s=0
    )
    plans = day.variants(runtime, request, params)
    if isinstance(plans, (Block, Conflict)):
        raise RuntimeError(plans.reason.key)
    return (base, *plans)


def _export(cache_root: Path, output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    for source in sorted(cache_root.glob("*/shapes/*/*.json")):
        destination = output / source.parent.name / source.name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)


def warm(output: Path, names: list[str] | None, time_limit_s: int) -> dict:
    catalog = builtin_files(DATA_DIR)
    chosen = tuple(dict.fromkeys(names)) if names else tuple(catalog)
    unknown = set(chosen) - catalog.keys()
    if unknown:
        raise ValueError(
            f"неизвестные дни: {', '.join(sorted(unknown))}; доступны: {', '.join(catalog)}"
        )
    started = time.monotonic()
    failed = []
    plans_count = legs = missing = 0
    with TemporaryDirectory(prefix="planner-warm-shapes-") as temporary:
        root = Path(temporary)
        runtime = _runtime(root)
        try:
            for name in chosen:
                print(f"{name}: расчёт и загрузка дорог", file=sys.stderr, flush=True)
                try:
                    plans = _plans(runtime, name, catalog[name], time_limit_s)
                    for index, plan in enumerate(plans):
                        label = "baseline" if index == 0 else OBJECTIVES[index - 1]
                        print(
                            f"{name}/{label}: загрузка дорог",
                            file=sys.stderr,
                            flush=True,
                        )
                        try:
                            count, absent = _trace(runtime, plan)
                        finally:
                            _export(root / "cache", output)
                        plans_count += 1
                        legs += count
                        missing += absent
                        print(
                            f"{name}/{label}: отрезков {count}, не загружено {absent}",
                            file=sys.stderr,
                            flush=True,
                        )
                except (OSError, ValueError, RuntimeError) as error:
                    failed.append(name)
                    print(f"{name}: {error}", file=sys.stderr, flush=True)
            _export(root / "cache", output)
        finally:
            runtime.store.close()
    files = list(output.glob("*/*.json"))
    return {
        "days": len(chosen),
        "plans": plans_count,
        "legs": legs,
        "missing_legs": missing,
        "failed_days": failed,
        "files": len(files),
        "bytes": sum(file.stat().st_size for file in files),
        "elapsed_s": round(time.monotonic() - started, 2),
        "output": str(output),
    }
