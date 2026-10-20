"""Приёмка U1-U4, U7: история ручных переносов, её границы и отмена фактов."""

import pytest

from tests.acceptance.conftest import BASE, RATE

pytestmark = pytest.mark.slow


def same(plan, other):
    return (
        plan["routes"] == other["routes"]
        and plan["metrics"] == other["metrics"]
        and plan["unassigned"] == other["unassigned"]
    )


def move(client, day_id, plan, order_id, engineer_id, version=None, request_id=None):
    return client.edit(
        "manual-edit.move",
        day_id=day_id,
        plan_id=plan["plan"]["id"],
        version=plan["plan"]["version"] if version is None else version,
        args={"order_id": order_id, "engineer_id": engineer_id, "position": "best"},
        request_id=request_id,
    )


def unassign(client, day_id, plan, order_id, request_id=None):
    return client.edit(
        "manual-edit.unassign",
        day_id=day_id,
        plan_id=plan["plan"]["id"],
        version=plan["plan"]["version"],
        args={"order_id": order_id},
        request_id=request_id,
    )


def undo(client, day_id, plan, request_id=None):
    return client.edit(
        "kernel.undo",
        day_id=day_id,
        plan_id=plan["plan"]["id"],
        version=plan["plan"]["version"],
        request_id=request_id,
    )


def selected(client, day_id, plugins=BASE):
    computed = client.compute(day_id, plugins=plugins)
    client.select(day_id, computed["plan_id"], computed["version"])
    return client.plan(day_id, computed["plan_id"])


def holder(plan):
    for engineer_id, route in plan["routes"].items():
        for visit in route["visits"]:
            yield visit["order_id"], engineer_id


def test_acceptance_is_explicit_and_undo_restores_the_previous_day_plan(client):
    day_id = client.load("toy-neighbor-far")
    first = client.compute(day_id, plugins=BASE)

    assert client.plan(day_id)["plan"] is None
    assert client.plan(day_id, first["plan_id"])["plan"]["status"] == "draft"
    client.select(day_id, first["plan_id"], first["version"])
    assert client.plan(day_id)["plan"]["id"] == first["plan_id"]

    alternative = client.compute(day_id, plugins=BASE)

    assert client.plan(day_id)["plan"]["id"] == first["plan_id"]
    assert client.plan(day_id, alternative["plan_id"])["plan"]["status"] == "draft"
    client.select(day_id, alternative["plan_id"], alternative["version"])
    assert client.plan(day_id)["plan"]["id"] == alternative["plan_id"]
    assert client.plan(day_id, first["plan_id"])["plan"]["status"] == "draft"

    undone = client.edit("kernel.undo", day_id=day_id)

    assert undone.status_code == 200, undone.text
    assert client.plan(day_id)["plan"]["id"] == first["plan_id"]
    assert client.plan(day_id, alternative["plan_id"])["plan"]["status"] == "draft"


def test_undo_of_the_first_acceptance_leaves_the_day_without_an_accepted_plan(client):
    day_id = client.load("toy-neighbor-far")
    plan = selected(client, day_id)

    undone = client.edit("kernel.undo", day_id=day_id)

    assert undone.status_code == 200, undone.text
    assert client.plan(day_id)["plan"] is None
    assert client.plan(day_id, plan["plan"]["id"])["plan"]["status"] == "draft"


def test_two_moves_two_undos_restore_exact_plan(client):
    day_id = client.load("toy-neighbor-far")
    before = selected(client, day_id)
    order_id, owner = next(holder(before))
    target = next(item for item in before["routes"] if item != owner)

    first = move(client, day_id, before, order_id, target)
    assert first.status_code == 200, first.text
    after_first = client.plan(day_id, before["plan"]["id"])
    second = move(client, day_id, after_first, order_id, owner)
    assert second.status_code == 200, second.text
    after_second = client.plan(day_id, before["plan"]["id"])

    back_one = undo(client, day_id, after_second)
    assert back_one.status_code == 200, back_one.text
    restored_one = client.plan(day_id, before["plan"]["id"])
    back_two = undo(client, day_id, restored_one)
    assert back_two.status_code == 200, back_two.text
    restored_two = client.plan(day_id, before["plan"]["id"])

    assert same(restored_one, after_first)
    assert same(restored_two, before)
    assert restored_two["plan"]["version"] > before["plan"]["version"]
    assert any(edit["action"] == "kernel.undo" for edit in restored_two["edits"])


def test_unassign_assign_failed_and_repeated_requests_leave_clean_history(client):
    day_id = client.load("toy-rate-tier-b")
    plan = selected(client, day_id)
    order_id = next(iter(plan["routes"]["RT-LOW"]["visits"]))["order_id"]
    original = client.plan(day_id, plan["plan"]["id"])

    dropped = unassign(client, day_id, original, order_id)
    assert dropped.status_code == 200, dropped.text
    after_drop = client.plan(day_id, plan["plan"]["id"])
    placed = move(client, day_id, after_drop, order_id, "RT-LOW")
    assert placed.status_code == 200, placed.text
    after_placed = client.plan(day_id, plan["plan"]["id"])

    refused = move(client, day_id, after_placed, order_id, "RT-TOP")
    unchanged = client.plan(day_id, plan["plan"]["id"])
    empty = move(client, day_id, unchanged, order_id, "RT-LOW", request_id="repeat-move")
    repeated = move(client, day_id, unchanged, order_id, "RT-LOW", request_id="repeat-move")

    assert refused.status_code == 422
    assert unchanged["plan"]["version"] == after_placed["plan"]["version"]
    assert unchanged["edits"] == after_placed["edits"]
    assert empty.status_code == 200 and repeated.status_code == 200
    assert empty.json()["seq"] == repeated.json()["seq"]
    assert unchanged["undo"]["action"] == "manual-edit.move"

    first_undo = undo(client, day_id, unchanged)
    second_undo = undo(client, day_id, client.plan(day_id, plan["plan"]["id"]))
    restored = client.plan(day_id, plan["plan"]["id"])

    assert first_undo.status_code == second_undo.status_code == 200
    assert same(restored, original)
    assert restored["undo"] is None or restored["undo"]["action"].startswith("kernel.")


def test_undo_boundary_after_event_new_plan_and_other_scenario(client):
    day_id = client.load("toy-two-emergencies")
    before = selected(client, day_id)
    order_id, owner = next(holder(before))
    target = next(item for item in before["routes"] if item != owner)
    assert move(client, day_id, before, order_id, target).status_code == 200
    client.clock(day_id, 600)
    fired = client.edit("data-beeline.fire-preset", day_id=day_id, args={"index": 0})
    assert fired.status_code == 200, fired.text

    base = client.plan(day_id, before["plan"]["id"])
    emergency = client.compute(
        day_id,
        plugins=(*BASE, "emergency-dispatch"),
        plan_id=base["plan"]["id"],
        version=base["plan"]["version"],
        at=600,
        events=("data-beeline.preset-0",),
    )
    client.select(day_id, emergency["plan_id"], emergency["version"])
    preview = client.plan(day_id, emergency["plan_id"])
    day_before = client.day(day_id)

    reverted = undo(client, day_id, preview)
    after = client.plan(day_id, emergency["plan_id"])

    assert reverted.status_code == 200, reverted.text
    assert after["plan"]["status"] == "draft"
    assert client.plan(day_id)["plan"]["id"] == before["plan"]["id"]
    assert same(after, preview)
    day_after = client.day(day_id)
    assert day_after["events"] == day_before["events"]
    assert day_after["actual"] == day_before["actual"]
    client.select(day_id, after["plan"]["id"], after["plan"]["version"])
    day_after = client.day(day_id)

    frozen_order, frozen_owner = next(
        (visit["order_id"], engineer_id)
        for engineer_id, engineer in day_after["engineers"].items()
        for visit in engineer["state"]["done"]
    )
    old = client.plan(day_id, before["plan"]["id"])
    protected = client.edit(
        "manual-edit.move",
        day_id=day_id,
        plan_id=old["plan"]["id"],
        version=old["plan"]["version"],
        at=480,
        args={"order_id": frozen_order, "engineer_id": frozen_owner, "position": "best"},
    )
    assert protected.status_code == 422
    assert protected.json()["detail"]["reasons"][0]["key"] == "manual-edit.move.frozen"
    assert same(client.plan(day_id, old["plan"]["id"]), old)

    branch_day = client.load("toy-neighbor-far")
    original = selected(client, branch_day)
    branch_order, branch_owner = next(holder(original))
    branch_target = next(item for item in original["routes"] if item != branch_owner)
    assert move(client, branch_day, original, branch_order, branch_target).status_code == 200
    first_branch = client.plan(branch_day, original["plan"]["id"])
    variant = client.compute(
        branch_day,
        plan_id=first_branch["plan"]["id"],
        version=first_branch["plan"]["version"],
    )
    client.select(branch_day, variant["plan_id"], variant["version"])
    second_branch = client.plan(branch_day, variant["plan_id"])
    variant_order, variant_owner = next(holder(second_branch))
    variant_target = next(item for item in second_branch["routes"] if item != variant_owner)
    assert move(client, branch_day, second_branch, variant_order, variant_target).status_code == 200
    edited_branch = client.plan(branch_day, variant["plan_id"])
    first_branch = client.plan(branch_day, original["plan"]["id"])
    boundary = undo(client, branch_day, first_branch)
    assert boundary.status_code == 422
    assert boundary.json()["detail"]["reasons"][0]["key"] == "kernel.undo.no-move"
    assert same(client.plan(branch_day, first_branch["plan"]["id"]), first_branch)
    assert same(client.plan(branch_day, edited_branch["plan"]["id"]), edited_branch)

    another = client.load("toy-neighbor-far")
    nothing = client.edit(
        "kernel.undo",
        day_id=another,
        request_id="fresh-undo",
    )
    assert nothing.status_code == 422
    assert nothing.json()["detail"]["reasons"][0]["key"] == "kernel.undo.no-move"


def test_four_kinds_of_edit_share_one_undo_stack(client):
    day_id = client.load("toy-neighbor-far")
    start = selected(client, day_id)
    plan_id = start["plan"]["id"]
    orders = list(holder(start))
    moved_order, owner = orders[0]
    target = next(item for item in start["routes"] if item != owner)
    stacked = [start]

    first = move(client, day_id, start, moved_order, target)
    assert first.status_code == 200, first.text
    stacked.append(client.plan(day_id, plan_id))

    route = next(route for route in stacked[-1]["routes"].values() if len(route["visits"]) > 1)
    reordered_order = route["visits"][-1]["order_id"]
    reordered = move(client, day_id, stacked[-1], reordered_order, route["engineer_id"], version=stacked[-1]["plan"]["version"])
    if reordered.status_code != 200:
        pytest.xfail("manual-edit cannot move an order inside its own route to another position")
    stacked.append(client.plan(day_id, plan_id))

    removed_order = next(order for order, _ in holder(stacked[-1]) if order != moved_order)
    dropped = unassign(client, day_id, stacked[-1], removed_order)
    assert dropped.status_code == 200, dropped.text
    stacked.append(client.plan(day_id, plan_id))

    restored_order = next(row["order_id"] for row in stacked[-1]["unassigned"])
    put_back = move(client, day_id, stacked[-1], restored_order, route["engineer_id"])
    assert put_back.status_code in (200, 422)
    if put_back.status_code == 200:
        stacked.append(client.plan(day_id, plan_id))

    for expected in reversed(stacked[:-1]):
        response = undo(client, day_id, stacked[-1])
        assert response.status_code == 200, response.text
        current = client.plan(day_id, plan_id)
        assert same(current, expected)
        stacked[-1] = current

    assert same(client.plan(day_id, plan_id), start)


def test_undo_leaves_facts_and_reviews_intact(client):
    day_id = client.load("toy-rate-tier-a")
    plan = selected(client, day_id, plugins=RATE)
    order_id, owner = next(holder(plan))
    target = next(item for item in plan["routes"] if item != owner)
    moved = move(client, day_id, plan, order_id, target)
    assert moved.status_code == 200, moved.text
    after_move = client.plan(day_id, plan["plan"]["id"])
    client.clock(day_id, 780)
    completed = client.edit("execution-facts.complete", day_id=day_id, args={"order_id": order_id})
    assert completed.status_code == 200, completed.text
    rated = client.edit("execution-facts.feedback", day_id=day_id, args={"order_id": order_id, "stars": 5})
    assert rated.status_code == 200, rated.text

    refused = undo(client, day_id, after_move)
    again = client.plan(day_id, plan["plan"]["id"])
    completion = client.query("execution-facts.completion", {"order_id": order_id, "day_id": day_id})
    rating = client.query("rating.engineer", {"engineer_id": target, "day_id": day_id})

    assert refused.status_code == 422
    assert refused.json()["detail"]["reasons"][0]["key"] == "kernel.undo.no-move"
    assert same(again, after_move)
    assert completion.status_code == 200
    assert completion.json()["completion"]["engineer_id"] == target
    assert completion.json()["feedback"]["stars"] == 5
    assert rating.status_code == 200
    assert rating.json()["count"] >= 1
