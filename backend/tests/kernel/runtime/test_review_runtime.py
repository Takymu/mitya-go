from dataclasses import replace

from planner.kernel.changes import REDO, UNDO, Committed, Put
from planner.kernel.records import Engineer, Plan
from planner.kernel.runtime import commands, day
from planner.kernel.runtime.store import open_store

from tests.kernel.runtime import test_end_to_end as end_to_end
from tests.kernel.runtime.test_end_to_end import CLOCK, DAY, DISPATCHER, PLUGINS, reversal

from tests.plugins.rating.test_rating import runtime_for

runtime = end_to_end.runtime


def draft(runtime, base=None):
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=day.params_for(runtime, ()), base_id=base)
    return day.commit(runtime, request, day.compute(runtime, request))


def test_selection_undo_restores_each_ancestor_layer_after_restart(runtime, tmp_path):
    parent = draft(runtime)
    reserve = Engineer(id="reserve", name="Резерв", mode="car")
    parent_layer = (Put(reserve),)
    runtime.store.set_layer(parent.id, parent_layer)
    child = draft(runtime, parent.id)
    sibling = draft(runtime, parent.id)
    updated = replace(reserve, name="Резерв ребёнка")
    child_layer = (Put(updated),)
    runtime.store.set_layer(child.id, child_layer)
    chosen = day.select(runtime, DISPATCHER, child.id)
    assert chosen.layers == {parent.id: parent_layer, child.id: child_layer}
    runtime.store.close()
    store = open_store(tmp_path / "store", runtime.registry((*PLUGINS, "toy-stamp")).record_types())
    runtime = replace(runtime, store=store)
    try:
        undone = commands.execute(runtime, reversal(UNDO, child.id, child.version), DISPATCHER)
        assert isinstance(undone, Committed)
        assert store.layer(parent.id) == parent_layer
        assert store.layer(child.id) == child_layer
        assert store.records(DAY.id).get(Engineer, reserve.id) is None
        assert store.records(DAY.id, parent.id).get(Engineer, reserve.id) == reserve
        assert store.records(DAY.id, sibling.id).get(Engineer, reserve.id) == reserve
        assert store.records(DAY.id, child.id).get(Engineer, reserve.id) == updated
        redone = commands.execute(runtime, reversal(REDO, child.id, undone.version), DISPATCHER)
        assert isinstance(redone, Committed)
        assert store.layer(parent.id) == store.layer(child.id) == ()
        assert store.records(DAY.id).get(Engineer, reserve.id) == updated
        assert store.records(DAY.id).get(Plan, child.id).status == "selected"
    finally:
        store.close()


def test_rating_siblings_ignore_used_snapshots_but_keep_input_checks(runtime_for):
    from planner.kernel.changes import Conflict
    from planner.kernel.settings import Layer
    from planner.plugins.rating import Used

    runtime = runtime_for()
    try:
        params = day.params_for(runtime, (Layer(name="plan", settings={"rating": {"priority": True}}),))
        request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params)
        first, sibling, changed_input = day.variants(runtime, request, (params, params, params))
        assert any(isinstance(change.record, Used) for change in runtime.store.layer(first.id))
        assert not isinstance(day.select(runtime, DISPATCHER, first.id), Conflict)
        assert day.selection_conflict(runtime, sibling) is None
        assert not isinstance(day.select(runtime, DISPATCHER, sibling.id), Conflict)
        runtime.store.apply(DAY.id, DISPATCHER, "input.change", [Put(replace(end_to_end.ENGINEERS[0], name="Другой"))], CLOCK)
        assert isinstance(day.selection_conflict(runtime, changed_input), Conflict)
        assert isinstance(day.select(runtime, DISPATCHER, changed_input.id), Conflict)
    finally:
        runtime.store.close()
