import sys
from dataclasses import dataclass, replace

import pytest

from planner.kernel.api import Outcome
from planner.kernel.changes import Block, Conflict, Put
from planner.kernel.records import Order, Plan
from planner.kernel.runtime import day
from planner.kernel.terms import Capacity, Demand, OrderWindow
from planner.kernel.vocabulary import Solution, Supports
from tests.kernel.runtime.test_calculation import make_runtime, morning_view, request
from tests.kernel.runtime.test_end_to_end import CLOCK, DAY, DISPATCHER, PLUGINS, module


@dataclass(frozen=True)
class FixedEngine:
    routes: dict

    def solve(self, instance, progress, view):
        return Solution(instance_id=instance.id, routes=self.routes)


BAD_ROUTES = {"e1": ("o1", "o2"), "e2": ("o3", "o4")}
GOOD_ROUTES = {"e1": ("o1", "o3"), "e2": ("o2", "o4")}
LIMITS = (
    (Capacity("e1", "stock", 1), Capacity("e2", "stock", 1), Demand("o1", "stock", 1), Demand("o2", "stock", 1)),
    (OrderWindow("o2", 540, 550),),
)


def admission_runtime(tmp_path, monkeypatch, terms, fallback=True):
    features = frozenset({"capacity", "order-window", "route-window", "drop-price"})
    engines = [
        module(
            name,
            lambda api, routes=routes: api.add("engine", FixedEngine(routes)),
            provides=("engine",),
            requires=("instance",),
            supports=Supports(features=features),
        )
        for name, routes in (("toy-invalid", BAD_ROUTES), ("toy-valid", GOOD_ROUTES))
    ]
    limits = module(
        "toy-limits",
        lambda api: api.add("constraints", lambda view, nodes: terms),
        uses=("capacity", "order-window"),
    )
    for plugin in (*engines, limits):
        monkeypatch.setitem(sys.modules, plugin.__name__, plugin)
    plugins = (*PLUGINS[:4], "toy-limits", "toy-invalid", *(("toy-valid",) if fallback else ()))
    return make_runtime(tmp_path, monkeypatch, plugins)


@pytest.mark.parametrize("terms", LIMITS, ids=["equipment", "customer-window"])
def test_invalid_engine_evaluation_falls_back_to_a_valid_engine(tmp_path, monkeypatch, terms):
    runtime = admission_runtime(tmp_path, monkeypatch, terms)
    invalid = morning_view(runtime).evaluate(BAD_ROUTES)
    assert invalid.violations

    outcome = day.compute(runtime, request(runtime))

    assert isinstance(outcome, Outcome)
    assert outcome.plan.routes == GOOD_ROUTES
    assert outcome.evaluation.violations == ()
    assert invalid.violations[0].message in outcome.plan.notes
    assert any(note.key == "kernel.engine.fallback" for note in outcome.plan.notes)


def test_compute_blocks_when_every_engine_evaluation_has_hard_violations(tmp_path, monkeypatch):
    runtime = admission_runtime(tmp_path, monkeypatch, LIMITS[0], fallback=False)

    outcome = day.compute(runtime, request(runtime))

    assert isinstance(outcome, Block)
    assert outcome.reason.key == "kernel.engine.none"
    assert runtime.store.records(DAY.id).all(Plan) == ()


def test_commit_rejects_a_strategy_outcome_with_hard_violations(tmp_path, monkeypatch):
    runtime = admission_runtime(tmp_path, monkeypatch, LIMITS[0])
    asked = request(runtime)
    outcome = day.compute(runtime, asked)
    invalid = morning_view(runtime).evaluate(BAD_ROUTES)
    forged = replace(outcome, plan=replace(outcome.plan, routes=BAD_ROUTES), evaluation=invalid)
    entries = runtime.store.journal(DAY.id)

    committed = day.commit(runtime, asked, forged)

    assert committed == Block(invalid.violations[0].message)
    assert runtime.store.journal(DAY.id) == entries
    assert runtime.store.records(DAY.id).all(Plan) == ()


def test_a_stale_invalid_outcome_still_reports_the_basis_conflict_first(tmp_path, monkeypatch):
    runtime = admission_runtime(tmp_path, monkeypatch, LIMITS[0])
    asked = request(runtime)
    outcome = day.compute(runtime, asked)
    invalid = morning_view(runtime).evaluate(BAD_ROUTES)
    changed = replace(runtime.store.records(DAY.id).get(Order, "o1"), fields={"edited": True})
    runtime.store.apply(DAY.id, DISPATCHER, "toy-edit.order", [Put(changed)], CLOCK)

    committed = day.commit(runtime, asked, replace(outcome, evaluation=invalid))

    assert isinstance(committed, Conflict)
    assert committed.reason.key == "kernel.basis.stale"


@pytest.mark.parametrize("cached", [False, True], ids=["reconstructed", "cached"])
def test_select_rejects_a_saved_plan_with_hard_violations(tmp_path, monkeypatch, cached):
    runtime = admission_runtime(tmp_path, monkeypatch, LIMITS[0])
    outcome = day.compute(runtime, request(runtime))
    invalid = morning_view(runtime).evaluate(BAD_ROUTES)
    plan = replace(outcome.plan, id="invalid-saved", routes=BAD_ROUTES)
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.commit", [Put(plan)], CLOCK)
    if cached:
        runtime.store.cache(plan.id, plan.version, invalid)
    entries = runtime.store.journal(DAY.id)

    selected = day.select(runtime, DISPATCHER, plan.id)

    assert selected == Block(invalid.violations[0].message)
    assert runtime.store.journal(DAY.id) == entries
    assert runtime.store.records(DAY.id).get(Plan, plan.id).status == "draft"


def test_unplaced_orders_remain_a_valid_engine_outcome(tmp_path, monkeypatch):
    runtime = admission_runtime(tmp_path, monkeypatch, LIMITS[0])
    monkeypatch.setattr(
        FixedEngine,
        "solve",
        lambda self, instance, progress, view: Solution(instance_id=instance.id, routes={"e1": ("o1",)}),
    )

    outcome = day.compute(runtime, request(runtime))

    assert isinstance(outcome, Outcome)
    assert outcome.evaluation.violations == ()
    assert outcome.evaluation.unassigned == ("o2", "o3", "o4")
