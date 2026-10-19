import json
from dataclasses import replace
from pathlib import Path

from planner.kernel.evaluation import Evaluation, Metric
from planner.kernel.messages import message
from planner.kernel.records import Day
from planner.kernel.runtime.read import answer
from planner.kernel.runtime.view import Runtime
from planner.kernel.settings import Layer
from planner.kernel.views import PlanTree
from tests.kernel.runtime.world import CLOCK, DAY, DISPATCHER, PLAN, MemoryStore

FIXTURE = Path(__file__).parents[5] / "frontend" / "src" / "kernel" / "fixtures" / "plan-tree.json"


def no_registry(plugins):
    raise AssertionError("дерево не пересчитывает планы")


def runtime_of(store):
    return Runtime(store=store, registry=no_registry, deployer=Layer(name="deployer"), clock=lambda: CLOCK)


def stored(expected):
    spec = PlanTree.model_validate(expected)
    nodes = [node for folder in spec.folders for node in folder.days]
    store = MemoryStore(day_list=tuple(sorted((node.day for node in nodes), key=lambda day: day.date)))
    for node in nodes:
        store.put(node.day.id, *(row.plan for row in node.plans))
        for row in node.plans:
            store.cache(row.plan.id, row.plan.version, Evaluation(routes={}, metrics=row.metrics))
    return store


def test_tree_groups_days_in_folders_with_the_stored_plan_metrics():
    expected = json.loads(FIXTURE.read_text(encoding="utf-8"))

    tree = answer(runtime_of(stored(expected)), DISPATCHER, "kernel.tree", {})

    assert tree.model_dump(mode="json") == expected


def test_tree_shows_no_metrics_for_a_plan_version_without_a_stored_schedule():
    store = MemoryStore()
    store.put(DAY.id, replace(PLAN, version=2))
    placed = Metric("kernel.placed", 2.0, message("kernel", "metric.placed"))
    store.cache(PLAN.id, 1, Evaluation(routes={}, metrics=(placed,)))

    tree = answer(runtime_of(store), DISPATCHER, "kernel.tree", {})

    assert [(row.plan.version, row.metrics) for row in tree.folders[0].days[0].plans] == [(2, ())]


def test_named_folders_come_first_by_name_and_keep_their_days_across_dates():
    folders = (None, "Запад", None, "Восток", "Запад")
    days = tuple(Day(id=f"d{n}", date=f"2026-08-1{n}", folder=folder) for n, folder in enumerate(folders))

    tree = answer(runtime_of(MemoryStore(day_list=days)), DISPATCHER, "kernel.tree", {})

    assert [(folder.name, [node.day.id for node in folder.days]) for folder in tree.folders] == [
        ("Восток", ["d3"]),
        ("Запад", ["d1", "d4"]),
        (None, ["d0", "d2"]),
    ]
