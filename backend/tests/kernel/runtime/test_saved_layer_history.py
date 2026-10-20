from dataclasses import replace

from planner.kernel.changes import UNDO, CommandCall, Committed, Put
from planner.kernel.records import Engineer, Plan
from planner.kernel.runtime import commands, day, saved
from planner.kernel.runtime.read.plan import open_plan
from tests.kernel.runtime.test_end_to_end import CLOCK, DAY, DISPATCHER, runtime


def test_loaded_selection_undo_restores_ancestor_layers_for_siblings(runtime):
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=day.params_for(runtime, ()))
    parent = day.commit(runtime, request, day.compute(runtime, request))
    children = tuple(replace(parent, id=f"child-{index}", parent_id=parent.id, name=f"Child {index}") for index in range(2))
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.commit", tuple(map(Put, children)), CLOCK)
    engineer = replace(runtime.store.records(DAY.id).get(Engineer, "e1"), name="Draft engineer")
    runtime.store.set_layer(parent.id, (Put(engineer),))
    day.select(runtime, DISPATCHER, children[0].id)
    view = open_plan(runtime, DISPATCHER, DAY.id, children[0].id)
    snapshot = saved.save(runtime, view, {"name": "Selection"})
    loaded = saved.load(runtime, view, {"saved_id": snapshot.result["saved_id"]})
    selected = runtime.store.records(loaded.day_id).get(Plan, loaded.plan_id)

    undone = commands.execute(runtime, CommandCall(name=UNDO, plan_id=selected.id, expected_version=selected.version, request_id="undo-loaded-selection"), DISPATCHER)

    assert isinstance(undone, Committed)
    assert runtime.store.layer(selected.parent_id) == (Put(engineer),)
    sibling = next(plan for plan in runtime.store.records(loaded.day_id).all(Plan) if plan.name == "Child 1")
    assert runtime.store.records(loaded.day_id, sibling.id).get(Engineer, "e1") == engineer
    assert runtime.store.records(loaded.day_id).get(Engineer, "e1") != engineer
