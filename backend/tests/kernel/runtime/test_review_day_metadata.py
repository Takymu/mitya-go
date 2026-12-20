from dataclasses import replace

import pytest

from planner.kernel.changes import REDO, UNDO, CommandCall, Committed, Conflict, Put
from planner.kernel.runtime import commands, day
from planner.plugins.data_beeline.systems import update_day

from tests.kernel.runtime import test_end_to_end as end_to_end
from tests.kernel.runtime.test_end_to_end import CLOCK, DAY, DISPATCHER
from tests.kernel.runtime.test_review_runtime import draft

runtime = end_to_end.runtime


def update(runtime, args):
    params = day.params_for(runtime, ())
    view = day.open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, 0), params)
    changes = update_day(args, view)
    runtime.store.apply(DAY.id, DISPATCHER, "data-beeline.day", changes, CLOCK)


def reverse(runtime, action):
    result = commands.execute(runtime, CommandCall(name=action, day_id=DAY.id, request_id=action), DISPATCHER)
    assert isinstance(result, Committed)


@pytest.mark.parametrize("action", [None, UNDO, REDO])
def test_title_edits_and_their_reversal_keep_existing_drafts_current(runtime, action):
    plan = draft(runtime)
    update(runtime, {"title": "Новое название"})
    if action is not None:
        reverse(runtime, UNDO)
    if action == REDO:
        reverse(runtime, REDO)
    assert day.selection_conflict(runtime, plan) is None
    assert not isinstance(day.select(runtime, DISPATCHER, plan.id), Conflict)


@pytest.mark.parametrize("change", [{"date": "2026-10-20"}, {"title": "Новое", "date": "2026-10-20"}])
@pytest.mark.parametrize("action", [None, UNDO, REDO])
def test_date_edits_and_their_reversal_still_invalidate_drafts(runtime, change, action):
    plan = draft(runtime)
    update(runtime, change)
    if action is not None:
        reverse(runtime, UNDO)
    if action == REDO:
        reverse(runtime, REDO)
    assert isinstance(day.selection_conflict(runtime, plan), Conflict)
    assert isinstance(day.select(runtime, DISPATCHER, plan.id), Conflict)


@pytest.mark.parametrize("metadata", [True, False])
def test_title_edit_during_calculation_can_commit_but_input_edit_cannot(runtime, metadata):
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=day.params_for(runtime, ()))
    outcome = day.compute(runtime, request)
    if metadata:
        update(runtime, {"title": "Название во время расчёта"})
    else:
        runtime.store.apply(DAY.id, DISPATCHER, "input.change", [Put(replace(end_to_end.ORDERS[0], fields={"changed": True}))], CLOCK)
    committed = day.commit(runtime, request, outcome)
    assert isinstance(committed, Conflict) is not metadata
