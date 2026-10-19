import pytest
from pydantic import ValidationError

from planner.kernel.changes import REDO, UNDO, Actor, CommandCall, Entry, redo_target, undo_target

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
