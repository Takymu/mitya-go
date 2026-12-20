import json
from dataclasses import replace
from pathlib import Path

from planner.kernel.evaluation import Evaluation, Metric
from planner.kernel.messages import message
from planner.kernel.changes import Conflict, Put
from planner.kernel.records import Day, Event
from planner.kernel.runtime import day
from planner.kernel.runtime.read import answer
from planner.kernel.runtime.view import Runtime
from planner.kernel.settings import Layer
from planner.kernel.views import PlanTree
from tests.kernel.runtime.world import CLOCK, DAY, DISPATCHER, PLAN, MemoryStore

FIXTURE = Path(__file__).parents[5] / "frontend" / "src" / "kernel" / "fixtures" / "plan-tree.json"


class RecordTypesOnly:
    """Реестр без расчёта: дерево узнаёт только виды записей."""

    def record_types(self):
        return ()


def no_registry(plugins):
    return RecordTypesOnly()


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
    for folder in expected["folders"]:
        for node in folder["days"]:
            for row in node["plans"]:
                row["edited"] = row["plan"]["origin"] == "manual"

    tree = answer(runtime_of(stored(expected)), DISPATCHER, "kernel.tree", {})

    assert tree.model_dump(mode="json") == PlanTree.model_validate(expected).model_dump(mode="json")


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


def test_tree_stale_reason_matches_selection_and_keeps_manual_edits_visible():
    store = MemoryStore()
    manual = replace(PLAN, origin="manual")
    selected = replace(PLAN, id="selected", status="selected")
    store.put(DAY.id, manual, selected)
    runtime = runtime_of(store)
    store.apply(DAY.id, DISPATCHER, "manual-edit.move", (Put(replace(manual, version=2)),), CLOCK)
    fresh = answer(runtime, DISPATCHER, "kernel.tree", {}).folders[0].days[0].plans[0]

    assert fresh.edited and not fresh.stale and fresh.stale_reason is None

    event = Event(id="changed", kind="engineer-delayed", at=600, data={"engineer_id": "e1", "minutes": 30})
    store.apply(DAY.id, DISPATCHER, "kernel.event", (Put(event),), CLOCK)
    rows = answer(runtime, DISPATCHER, "kernel.tree", {}).folders[0].days[0].plans
    rejected = day.select(runtime, DISPATCHER, manual.id)

    assert isinstance(rejected, Conflict)
    assert rows[0].stale and rows[0].edited and rows[0].stale_reason == rejected.reason
    assert not rows[1].stale and not rows[1].edited and rows[1].stale_reason is None
