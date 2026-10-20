from dataclasses import replace

import pytest

from planner.kernel.changes import CommandCall, Committed, Conflict
from planner.kernel.evaluation import Evaluation
from planner.kernel.records import Plan
from planner.kernel.runtime.commands import Rejected, execute
from tests.kernel.runtime.world import DAY, DISPATCHER, PLAN


def call(name, **fields):
    return CommandCall(
        name=name,
        **({"day_id": DAY.id, "plan_id": PLAN.id, "expected_version": PLAN.version, "request_id": "plan-action"} | fields),
    )


def test_rename_preserves_the_routes_execution_and_cached_metrics(world):
    original = replace(PLAN, status="selected")
    world.store.put(DAY.id, original)
    evaluation = Evaluation(routes={})
    world.store.cache(PLAN.id, PLAN.version, evaluation)
    request = call("kernel.rename", args={"name": "  Новый план  "})

    response = execute(world.runtime, request, DISPATCHER)

    assert isinstance(response, Committed)
    assert world.plan() == replace(original, name="Новый план", version=2)
    assert world.store.cached(PLAN.id, 2) == evaluation
    assert response.result == {"name": "Новый план"}
    assert execute(world.runtime, request, DISPATCHER) == response
    assert len(world.store.journal(DAY.id)) == 1


@pytest.mark.parametrize("name", [None, "", "  ", 42, "a" * 201])
def test_rename_rejects_invalid_names_without_changes(world, name):
    response = execute(world.runtime, call("kernel.rename", args={"name": name}), DISPATCHER)

    assert isinstance(response, Rejected)
    assert response.reasons[0].key == "kernel.request.invalid"
    assert world.plan() == PLAN
    assert world.store.journal(DAY.id) == ()


def test_delete_removes_only_the_target_and_replays_without_requiring_the_deleted_plan(world):
    other = replace(PLAN, id="other", status="selected")
    world.store.put(DAY.id, other)
    request = call("kernel.delete")

    response = execute(world.runtime, request, DISPATCHER)

    assert isinstance(response, Committed)
    assert world.plan() is None
    assert world.store.records(DAY.id).get(Plan, other.id) == other
    assert response.result == {"deleted": PLAN.id}
    assert execute(world.runtime, request, DISPATCHER) == response
    assert len(world.store.journal(DAY.id)) == 1


@pytest.mark.parametrize(
    ("updates", "reason"),
    [
        ({"origin": "baseline"}, "kernel.plan.delete-baseline"),
        ({"engine": "engine-baseline@1.0.0"}, "kernel.plan.delete-baseline"),
        ({"status": "selected"}, "kernel.plan.delete-selected"),
    ],
)
def test_delete_preserves_baseline_and_active_execution(world, updates, reason):
    original = replace(PLAN, **updates)
    world.store.put(DAY.id, original)

    response = execute(world.runtime, call("kernel.delete"), DISPATCHER)

    assert isinstance(response, Rejected)
    assert response.reasons[0].key == reason
    assert world.plan() == original
    assert world.store.journal(DAY.id) == ()


def test_delete_preserves_a_parent_used_by_another_plan(world):
    child = replace(PLAN, id="child", parent_id=PLAN.id)
    world.store.put(DAY.id, child)

    response = execute(world.runtime, call("kernel.delete"), DISPATCHER)

    assert isinstance(response, Rejected)
    assert response.reasons[0].key == "kernel.plan.delete-parent"
    assert world.plan() == PLAN
    assert world.store.records(DAY.id).get(Plan, child.id) == child


@pytest.mark.parametrize("name", ["kernel.rename", "kernel.delete"])
def test_plan_actions_keep_version_and_missing_plan_guards(world, name):
    stale = execute(world.runtime, call(name, expected_version=0, args={"name": "New"}), DISPATCHER)
    missing = execute(world.runtime, call(name, plan_id="missing", args={"name": "New"}), DISPATCHER)

    assert isinstance(stale, Conflict)
    assert isinstance(missing, Rejected)
    assert missing.reasons[0].key == "kernel.plan.missing"
    assert world.plan() == PLAN
    assert world.store.journal(DAY.id) == ()
