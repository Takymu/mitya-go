import json
from dataclasses import replace
from queue import Queue
from types import SimpleNamespace

from planner import warm_shapes
from planner.kernel.records import Plan
from planner.kernel.route_geometry import cached_shape_leg, shape_leg_path
from planner.kernel.settings import VariantParams


def test_default_variants_match_the_plus_button(tmp_path):
    runtime = warm_shapes._runtime(tmp_path)
    try:
        params = warm_shapes.default_variants(runtime, 20)
    finally:
        runtime.store.close()

    assert len(params) == 3
    for variant in params:
        assert (
            "lunch-break" not in variant.plugins
            and "duration-variable" not in variant.plugins
        )
        assert variant.settings["kernel"]["time_limit_s"] == 20
        assert variant.settings["kernel"]["no_improve_s"] == 6
        assert variant.settings["rating"]["priority"] is False
    assert "fleet-size" in params[0].plugins and "load-balance" not in params[0].plugins
    assert params[0].settings["fleet-size"]["min_engineers"] is True
    assert params[0].settings["fleet-size"]["engineers"] is None
    assert (
        "fleet-size" not in params[1].plugins
        and "load-balance" not in params[1].plugins
    )
    assert "fleet-size" not in params[2].plugins and "load-balance" in params[2].plugins


def test_prefetch_only_queues_routes_and_limits_background_workers(monkeypatch):
    queued = Queue(maxsize=2)
    workers = []
    monkeypatch.setattr(warm_shapes, "_queue", queued)
    monkeypatch.setattr(warm_shapes, "_started", False)
    monkeypatch.setattr(
        warm_shapes.threading,
        "Thread",
        lambda **kwargs: SimpleNamespace(start=lambda: workers.append(kwargs)),
    )
    plan = Plan(
        id="p",
        day_id="demo",
        version=1,
        params=VariantParams(),
        routes={
            "e1": ("o1",),
            "empty": (),
            "e2": ("o2",),
            "e3": ("o3",),
        },
    )
    runtime = object()

    warm_shapes.prefetch(runtime, plan)

    assert len(workers) == warm_shapes.PREFETCH_WORKERS
    assert all(worker["daemon"] for worker in workers)
    assert [queued.get_nowait(), queued.get_nowait()] == [
        (runtime, plan, "e1"),
        (runtime, plan, "e2"),
    ]


def test_only_the_server_router_activates_commit_prefetch(monkeypatch, tmp_path):
    from fastapi import APIRouter
    from planner.api import kernel

    runtime = warm_shapes._runtime(tmp_path)
    monkeypatch.setattr(kernel, "runtime", lambda: runtime)
    monkeypatch.setattr(kernel, "bootstrap", lambda built: None)
    monkeypatch.setattr(kernel.http, "router", lambda *args: APIRouter())
    monkeypatch.setattr(
        kernel.threading, "Thread", lambda **kwargs: SimpleNamespace(start=lambda: None)
    )
    monkeypatch.setattr(kernel, "ACTIVE", None)
    try:
        assert runtime.on_plan_commit is None
        kernel.router()
        assert kernel.ACTIVE.on_plan_commit is warm_shapes.prefetch
    finally:
        runtime.store.close()


def test_warm_exports_shapes_for_every_catalog_day(monkeypatch, tmp_path):
    closed = []
    runtime = SimpleNamespace(store=SimpleNamespace(close=lambda: closed.append(True)))
    source = tmp_path / "scenario.json"
    source.write_text("{}")
    monkeypatch.setattr(
        warm_shapes, "builtin_files", lambda folder: {"demo": source, "vostok": source}
    )

    def load(root):
        cached = root / "cache" / "travel-basic" / "shapes" / "foot" / "leg.json"
        cached.parent.mkdir(parents=True)
        cached.write_text("[[55.0,37.0],[55.1,37.1],[55.2,37.2]]")
        return runtime

    plan = Plan(id="p", day_id="demo", version=1, params=VariantParams(), routes={})
    days = []
    monkeypatch.setattr(warm_shapes, "_runtime", load)
    monkeypatch.setattr(
        warm_shapes,
        "_plans",
        lambda runtime, name, *rest: days.append(name) or (replace(plan, day_id=name),),
    )
    monkeypatch.setattr(warm_shapes, "_trace", lambda *args: (2, 0))

    result = warm_shapes.warm(tmp_path / "output", None, 20)

    assert days == ["demo", "vostok"] and closed == [True]
    assert (
        result["days"],
        result["plans"],
        result["legs"],
        result["missing_legs"],
    ) == (2, 2, 4, 0)
    assert result["bytes"] == (tmp_path / "output" / "foot" / "leg.json").stat().st_size


def test_warm_exports_required_supplied_shapes_without_unrelated_legs(monkeypatch, tmp_path):
    runtime = SimpleNamespace(store=SimpleNamespace(close=lambda: None))
    source = tmp_path / "scenario.json"
    source.write_text("{}")
    shipped = tmp_path / "shipped"
    points = ((55.0, 37.0), (55.1, 37.1))
    supplied = shape_leg_path(shipped, points, "foot")
    supplied.parent.mkdir(parents=True)
    supplied.write_text("[[55.0,37.0],[55.05,37.06],[55.1,37.1]]")
    (supplied.parent / "unrelated.json").write_text("[[56.0,38.0],[56.1,38.1]]")
    monkeypatch.setattr(warm_shapes, "builtin_files", lambda folder: {"demo": source})
    caches = []

    def load(root):
        caches.append(root / "cache" / "travel-basic")
        return runtime

    def trace(runtime, plan):
        line = cached_shape_leg(points, "foot", caches[0], shipped)
        return 1, int(line is None)

    plan = Plan(id="p", day_id="demo", version=1, params=VariantParams(), routes={})
    monkeypatch.setattr(warm_shapes, "_runtime", load)
    monkeypatch.setattr(warm_shapes, "_plans", lambda *args: (plan,))
    monkeypatch.setattr(warm_shapes, "_trace", trace)

    result = warm_shapes.warm(tmp_path / "output", None, 20)

    assert result["missing_legs"] == 0
    exported = shape_leg_path(tmp_path / "output", points, "foot")
    assert exported.is_file()
    assert json.loads(exported.read_text()) == json.loads(supplied.read_text())
    assert list((tmp_path / "output").rglob("*.json")) == [exported]
