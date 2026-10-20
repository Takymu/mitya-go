from dataclasses import dataclass

import pytest
from pydantic import ValidationError

from planner.kernel.changes import REDO, UNDO, Actor, CommandCall, Entry, Put, move_target, redo_target, undo_target
from planner.kernel.records import Event, Plan, StatusFact
from planner.kernel.settings import VariantParams

DISPATCHER = Actor(kind="session", id="s1")


def test_undo_entry_names_the_entry_it_reverts():
    undo = Entry(
        seq=3, day_id="d1", actor=DISPATCHER, action=UNDO, changes=(), undo=(), at="2026-10-19T10:00:00", reverts=2,
    )

    assert undo.reverts == 2


def _journal(*steps):
    entries = []
    for seq, (action, reverts) in enumerate(steps, start=1):
        entries.append(
            Entry(
                seq=seq, day_id="d1", actor=DISPATCHER, action=action, changes=(), undo=(),
                at="2026-10-19T10:00:00", reverts=reverts,
            )
        )
    return entries


def test_second_redo_brings_back_the_command_undone_first():
    journal = _journal(("move", None), ("move", None), ("move", None), (UNDO, 3), (UNDO, 2), (REDO, 5))

    assert redo_target(journal, DISPATCHER) == 4


def test_undo_after_redo_reverts_the_redone_command():
    journal = _journal(("move", None), ("move", None), (UNDO, 2), (REDO, 3))

    assert undo_target(journal, DISPATCHER) == 2


@pytest.mark.parametrize("at", [-1, 1440])
def test_command_minute_outside_the_day_is_rejected(at):
    with pytest.raises(ValidationError):
        CommandCall(name="manual-edit.move", day_id="d1", at=at, request_id="r1")


def test_command_on_a_plan_names_the_version_it_was_built_from():
    with pytest.raises(ValidationError):
        CommandCall(name="manual-edit.move", plan_id="p1", request_id="r1")


def test_replay_digest_ignores_the_request_id_and_key_order():
    first = CommandCall(name="manual-edit.move", args={"order": "o1", "to": "e2"}, day_id="d1", request_id="r1")
    replay = CommandCall(name="manual-edit.move", args={"to": "e2", "order": "o1"}, day_id="d1", request_id="r2")

    assert first.digest() == replay.digest()


def test_replay_digest_differs_for_another_command():
    first = CommandCall(name="manual-edit.move", args={"order": "o1", "to": "e2"}, day_id="d1", request_id="r1")
    other = CommandCall(name="manual-edit.move", args={"order": "o1", "to": "e3"}, day_id="d1", request_id="r1")

    assert first.digest() != other.digest()


@dataclass(frozen=True)
class Review:
    id: str


def plan(plan_id="p1"):
    return Plan(id=plan_id, day_id="d1", version=1, routes={}, params=VariantParams())


MOVE = (Put(plan()),)
REVIEW = (Put(Review("e1")),)
FACT = (Put(StatusFact("e1", "o1", "finished", 36000)),)
EVENT = (Put(Event(id="ev1", at=600, kind="order-added", data={"order_id": "o9"})),)
OTHER_BRANCH = (Put(plan("p2")),)


def _entry(seq, action, changes, reverts=None, actor=DISPATCHER):
    return Entry(
        seq=seq, day_id="d1", actor=actor, action=action, changes=changes, undo=(), at="2026-10-19T10:00:00",
        reverts=reverts,
    )


def _entries(*steps):
    return [_entry(seq, *step) for seq, step in enumerate(steps, start=1)]


def test_ctrl_z_takes_the_last_move_of_the_plan_and_skips_a_later_review():
    journal = _entries(("move", MOVE), ("move", MOVE), ("review", REVIEW))

    assert move_target(journal, DISPATCHER, "p1") == 2


def test_ctrl_z_after_an_undo_takes_the_move_before_it():
    journal = _entries(("move", MOVE), ("move", MOVE), (UNDO, MOVE, 2, DISPATCHER))

    assert move_target(journal, DISPATCHER, "p1") == 1


@pytest.mark.parametrize("boundary", [FACT, EVENT, OTHER_BRANCH], ids=["fact", "event", "branch"])
def test_ctrl_z_does_not_cross_a_fact_an_event_or_another_branch(boundary):
    journal = _entries(("move", MOVE), ("kernel.facts", boundary, None, Actor(kind="kernel", id="kernel")))

    assert move_target(journal, DISPATCHER, "p1") is None
