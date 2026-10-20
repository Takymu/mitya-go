import errno
import json
import os
import pathlib
import subprocess
import sys
import threading
from types import SimpleNamespace

import pytest
from planner.kernel.changes import Actor, Committed, Put
from planner.kernel.evaluation import Evaluation
from planner.kernel.records import (
    Day,
    Engineer,
    Event,
    Order,
    Plan,
    PositionFact,
    RecordType,
    StatusFact,
)
from planner.kernel.runtime.store import actual_routes, open_store
from planner.plugins.execution_facts import Feedback, feedback

from tests.kernel.runtime import test_compute_operation as compute_operation
from tests.kernel.runtime import test_end_to_end as end_to_end
from tests.kernel.runtime.test_compute_operation import computed
from tests.kernel.runtime.test_end_to_end import (
    CLOCK,
    DAY,
    DEPOT,
    DISPATCHER,
    PLUGINS,
    move_call,
    stored,
)
from tests.kernel.runtime.test_store import BINDING, NOTE, Binding, Note

runtime = end_to_end.runtime
selected = end_to_end.selected
client = compute_operation.client
OPEN = pathlib.Path.open
REPLACE = os.replace


def refuse_replace(monkeypatch):
    def replace(source, target):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", replace)


def refuse_open_of_a_temporary_file(monkeypatch):
    def opened(path, *args, **kwargs):
        if path.suffix == ".tmp":
            raise OSError("disk full")
        return OPEN(path, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "open", opened)


def refuse_a_read_only_disk(monkeypatch):
    def unlinked(path, missing_ok=False):
        raise OSError(errno.EROFS, "read-only file system")

    refuse_open_of_a_temporary_file(monkeypatch)
    monkeypatch.setattr(pathlib.Path, "unlink", unlinked)


def refuse_replace_and_reads(monkeypatch):
    def read(path, *args, **kwargs):
        raise OSError(errno.EIO, "input/output error")

    refuse_replace(monkeypatch)
    monkeypatch.setattr(pathlib.Path, "read_text", read)


def refuse_the_second_replace(monkeypatch):
    calls = []

    def replace(source, target):
        calls.append(target)
        if len(calls) == 2:
            raise OSError(errno.EIO, "input/output error")
        REPLACE(source, target)

    monkeypatch.setattr(os, "replace", replace)


def refuse_saves_after_the_first(monkeypatch, store):
    save, calls = store.save, []

    def counted():
        calls.append(None)
        if len(calls) > 1:
            refuse_replace(monkeypatch)
        save()

    monkeypatch.setattr(store, "save", counted)


FAILURES = pytest.mark.parametrize(
    "fail", [refuse_replace, refuse_open_of_a_temporary_file, refuse_a_read_only_disk, refuse_replace_and_reads]
)


def disk(root):
    return {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def plan_ids(client):
    tree = client.post("/api/queries/kernel.tree", json={}).json()
    return {row["plan"]["id"] for folder in tree["folders"] for node in folder["days"] for row in node["plans"]}


@FAILURES
def test_a_failed_save_answers_503_and_leaves_memory_and_disk_as_they_were(
    runtime, selected, client, monkeypatch, tmp_path, fail
):
    root = tmp_path / "store"
    before, journal = disk(root), runtime.store.journal(DAY.id)
    fail(monkeypatch)

    response = client.post("/api/commands", content=move_call(selected).model_dump_json())

    monkeypatch.undo()
    runtime.store.close()
    reopened = open_store(root, runtime.registry(PLUGINS).record_types())
    assert response.status_code == 503 and response.json()["detail"]["key"] == "kernel.store.failed"
    assert stored(runtime, selected.id).version == selected.version
    assert runtime.store.journal(DAY.id) == journal
    assert reopened.records(DAY.id).get(Plan, selected.id).version == selected.version
    assert disk(root) == before


@FAILURES
def test_the_next_command_after_a_failed_save_writes_only_its_own_change(
    runtime, selected, client, monkeypatch, tmp_path, fail
):
    journal = runtime.store.journal(DAY.id)
    with monkeypatch.context() as broken:
        fail(broken)
        client.post("/api/commands", content=move_call(selected).model_dump_json())

    response = client.post("/api/commands", content=move_call(selected).model_dump_json())

    runtime.store.close()
    reopened = open_store(tmp_path / "store", runtime.registry(PLUGINS).record_types())
    assert response.status_code == 200 and response.json()["version"] == selected.version + 1
    assert reopened.journal(DAY.id)[:-1] == journal
    assert [entry.action for entry in reopened.journal(DAY.id)[len(journal):]] == ["toy-edit.move"]
    assert reopened.records(DAY.id).get(Plan, selected.id).version == selected.version + 1


@FAILURES
def test_a_computed_plan_that_was_not_saved_fails_and_stays_out_of_the_tree(
    runtime, selected, client, monkeypatch, fail
):
    fail(monkeypatch)

    state = computed(client)

    monkeypatch.undo()
    assert state["state"] == "failed"
    assert plan_ids(client) == {selected.id}


@FAILURES
def test_a_day_created_by_an_import_whose_first_save_failed_is_gone(runtime, selected, client, monkeypatch, fail):
    fail(monkeypatch)

    response = client.post("/api/imports/toy-data.orders", files=[("files", ("orders.xlsx", b"x"))])

    monkeypatch.undo()
    assert response.status_code == 503 and response.json()["detail"]["key"] == "kernel.store.failed"
    assert [day.id for day in runtime.store.days()] == [DAY.id]
    assert runtime.store.records(DAY.id).all(Day) == (DAY,)


def test_overlapping_transactions_keep_a_later_replacement_out_of_an_earlier_rollback(tmp_path, monkeypatch):
    store = open_store(tmp_path, ())
    first, failed, last = Order("o1", None), Order("o1", DEPOT), Order("o1", None, fields={"last": True})
    store.apply(DAY.id, DISPATCHER, "import", (Put(DAY), Put(first)), CLOCK)
    store.save()
    held, attempting, release, done = (threading.Event() for _ in range(4))
    errors = []

    def failing():
        try:
            with store.transaction():
                store.apply(DAY.id, DISPATCHER, "failed", (Put(failed),), CLOCK)
                held.set()
                assert release.wait(5)
                with monkeypatch.context() as broken:
                    refuse_replace(broken)
                    with pytest.raises(OSError):
                        store.save()
                assert store.records(DAY.id).get(Order, "o1") == first
        except BaseException as error:
            errors.append(error)

    def succeeding():
        try:
            assert held.wait(5)
            attempting.set()
            with store.transaction():
                store.apply(DAY.id, DISPATCHER, "last", (Put(last),), CLOCK)
                store.save()
            done.set()
        except BaseException as error:
            errors.append(error)

    writers = [threading.Thread(target=failing), threading.Thread(target=succeeding)]
    for writer in writers:
        writer.start()
    assert attempting.wait(5)
    blocked = not done.wait(0.1)
    release.set()
    for writer in writers:
        writer.join(5)
    assert blocked and not errors and done.is_set()
    assert not any(writer.is_alive() for writer in writers)
    assert store.records(DAY.id).get(Order, "o1") == last
    assert [(entry.seq, entry.action) for entry in store.journal(DAY.id)] == [(1, "import"), (2, "last")]
    store.close()
    reopened = open_store(tmp_path, ())
    assert reopened.records(DAY.id).get(Order, "o1") == last
    assert reopened.last_seq(DAY.id) == 2


def test_a_failed_save_keeps_hook_entries_of_a_command_already_on_disk(tmp_path, monkeypatch):
    store = open_store(tmp_path, ())
    command = store.apply(DAY.id, DISPATCHER, "toy-edit.add", (Put(DAY),), CLOCK, request_id="r1")
    store.remember("r1", Committed(seq=command.seq, day_id=DAY.id), DISPATCHER)
    store.save()
    dispatch = (Put(PositionFact("e1", 36000, DEPOT)),)
    store.apply(DAY.id, Actor("plugin", "toy-emergency"), "after:event", dispatch, CLOCK, cause=command.seq)
    with monkeypatch.context() as broken:
        refuse_replace(broken)
        with pytest.raises(OSError):
            store.save()

    store.save()

    store.close()
    reopened = open_store(tmp_path, ())
    assert [entry.action for entry in reopened.journal(DAY.id)] == ["toy-edit.add", "after:event"]
    assert reopened.records(DAY.id).all(PositionFact) == (PositionFact("e1", 36000, DEPOT),)


def test_a_compute_saves_its_plan_and_reply_together_before_a_retry(
    runtime, selected, client, monkeypatch
):
    with monkeypatch.context() as broken:
        refuse_saves_after_the_first(broken, runtime.store)
        first = computed(client)

    retried = computed(client)

    assert first["state"] == "done" and retried["state"] == "done"
    assert first["result"] == retried["result"]
    assert plan_ids(client) == {selected.id, json.loads(retried["result"])["plan_id"]}


def test_a_save_cut_between_two_file_replacements_is_whole_in_memory_and_after_a_restart(
    runtime, selected, client, monkeypatch, tmp_path
):
    with monkeypatch.context() as broken:
        refuse_the_second_replace(broken)
        response = client.post("/api/commands", content=move_call(selected).model_dump_json())

    runtime.store.close()
    reopened = open_store(tmp_path / "store", runtime.registry(PLUGINS).record_types())
    assert response.status_code == 200 and response.json()["version"] == selected.version + 1
    assert stored(runtime, selected.id).version == selected.version + 1
    assert reopened.records(DAY.id).get(Plan, selected.id).version == selected.version + 1
    assert reopened.journal(DAY.id) == runtime.store.journal(DAY.id)
    assert reopened.reply("r1", DISPATCHER) == Committed.model_validate(response.json())


@pytest.mark.parametrize("cut", ["partial-append", "after-appends"])
def test_recovery_completes_journal_reply_and_snapshots_after_a_crash(tmp_path, monkeypatch, cut):
    from planner.kernel.runtime import store as storage

    root = tmp_path / "store"
    store = open_store(root, (BINDING,))
    store.apply(DAY.id, DISPATCHER, "import", (Put(DAY),), CLOCK)
    store.save()
    fact = PositionFact("e1", 36000, DEPOT)
    entry = store.apply(DAY.id, DISPATCHER, "fact", (Put(fact), Put(Binding("phone", "e1"))), CLOCK)
    store.set_layer("p1", (Put(Engineer("e2", "Petrov", "car")),))
    store.cache("p1", 1, Evaluation(routes={}, unassigned=("o1",)))
    store.remember("r1", Committed(seq=entry.seq, day_id=DAY.id), DISPATCHER)
    with monkeypatch.context() as broken:
        if cut == "partial-append":
            def interrupted(path, items):
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("ab") as file:
                    file.write(b'{"seq":')
                raise OSError("crash during append")

            broken.setattr(storage, "_append_jsonl", interrupted)
            store.save()
        else:
            def interrupted(source, target):
                if target == root / "store.json":
                    raise SystemExit("crash after appends")
                REPLACE(source, target)

            broken.setattr(os, "replace", interrupted)
            with pytest.raises(SystemExit):
                store.save()

    store.close()
    reopened = open_store(root, (BINDING,))
    assert reopened.journal(DAY.id)[-1] == entry
    assert reopened.records(DAY.id).get(PositionFact, fact.id) == fact
    assert reopened.records(DAY.id).get(Binding, "phone") == Binding("phone", "e1")
    assert reopened.reply("r1", DISPATCHER) == Committed(seq=entry.seq, day_id=DAY.id)
    assert reopened.layer("p1") == (Put(Engineer("e2", "Petrov", "car")),)
    assert reopened.cached("p1", 1) == Evaluation(routes={}, unassigned=("o1",))
    reopened.close()
    assert open_store(root, (BINDING,)).journal(DAY.id)[-1] == entry


def test_feedback_replacement_and_failed_save_leave_one_actual_visit(tmp_path, monkeypatch):
    root = tmp_path / "store"
    store = open_store(root, (RecordType("execution-facts.feedback", Feedback, scope="global"),))
    done = StatusFact("e1", "o1", "finished", 36000)
    store.apply(DAY.id, DISPATCHER, "facts", (Put(DAY), Put(done)), CLOCK)
    store.save()
    view = SimpleNamespace(
        day=SimpleNamespace(day_id=DAY.id, at_s=done.at_s),
        now=CLOCK,
        all=lambda kind: store.records(DAY.id).all(kind),
        get=lambda kind, id: store.records(DAY.id).get(kind, id),
    )
    changes = feedback({"order_id": "o1", "stars": 5}, view)
    store.apply(DAY.id, DISPATCHER, "feedback", changes, CLOCK)
    assert len(actual_routes(store.records(DAY.id), 36000)["e1"].visits) == 1
    with monkeypatch.context() as broken:
        refuse_replace(broken)
        with pytest.raises(OSError):
            store.save()
    assert len(actual_routes(store.records(DAY.id), 36000)["e1"].visits) == 1
    assert store.last_seq(DAY.id) == 1
    store.close()
    store = open_store(root, (RecordType("execution-facts.feedback", Feedback, scope="global"),))
    assert store.last_seq(DAY.id) == 1
    store.apply(DAY.id, DISPATCHER, "feedback", changes, CLOCK)
    store.save()
    store.close()
    reopened = open_store(root, (RecordType("execution-facts.feedback", Feedback, scope="global"),))
    assert len(actual_routes(reopened.records(DAY.id), 36000)["e1"].visits) == 1


@pytest.mark.parametrize("name", ["days/d1.journal.jsonl", "replies.jsonl"])
@pytest.mark.parametrize("invalid", [b'{"seq": invalid}\n', b'{"seq": 999}\n', b'[]\n', b'bad\r{}\n'])
def test_complete_invalid_log_records_fail_closed_without_removing_a_valid_suffix(tmp_path, name, invalid):
    store = open_store(tmp_path, ())
    store.apply("d1", DISPATCHER, "import", (Put(Day("d1", "2026-10-19")),), CLOCK)
    store.save()
    store.apply("d1", DISPATCHER, "fact", (Put(PositionFact("e1", 36000, DEPOT)),), CLOCK)
    store.remember("r1", Committed(seq=2, day_id="d1"), DISPATCHER)
    store.save()
    store.close()
    path = tmp_path / name
    valid = path.read_bytes()
    before = valid + invalid + valid
    path.write_bytes(before)

    with pytest.raises(ValueError) as refused:
        open_store(tmp_path, ())

    reason = refused.value.args[0]
    assert reason.key == "kernel.store.record"
    assert reason.params == {"path": str(path), "line": 2}
    assert path.read_bytes() == before


@pytest.mark.parametrize("error_type", [ValueError, RuntimeError])
def test_a_rejected_journal_migration_keeps_every_complete_record(tmp_path, error_type):
    store = open_store(tmp_path, (NOTE,))
    store.apply("d1", DISPATCHER, "import", (Put(Day("d1", "2026-10-19")),), CLOCK)
    store.save()
    store.apply("d1", DISPATCHER, "note", (Put(Note("o1", "text")),), CLOCK)
    store.save()
    store.apply("d1", DISPATCHER, "last", (Put(Order("o2", None)),), CLOCK)
    store.save()
    store.close()
    path = tmp_path / "days" / "d1.journal.jsonl"
    before = path.read_bytes()

    def rejected(data):
        raise error_type("unsupported record migration")

    binding = RecordType(NOTE.kind, Note, 2, {1: rejected})
    with pytest.raises(ValueError) as refused:
        open_store(tmp_path, (binding,))

    reason = refused.value.args[0]
    assert reason.key == "kernel.store.record" and reason.params == {"path": str(path), "line": 1}
    assert isinstance(refused.value.__cause__, error_type)
    assert path.read_bytes() == before


def test_the_store_root_has_one_writer_until_explicit_close(tmp_path):
    store = open_store(tmp_path, ())
    with pytest.raises(ValueError) as refused:
        open_store(tmp_path, ())
    assert refused.value.args[0].key == "kernel.store.locked"
    assert refused.value.args[0].params == {"path": str(tmp_path)}

    script = """
import sys
from pathlib import Path
from planner.kernel.runtime.store import open_store
try:
    open_store(Path(sys.argv[1]), ())
except ValueError as error:
    assert error.args[0].key == 'kernel.store.locked'
    assert error.args[0].params['path'] == sys.argv[1]
else:
    raise AssertionError('second writer opened the store')
"""
    child = subprocess.run([sys.executable, "-c", script, str(tmp_path)], capture_output=True, text=True, timeout=10)
    assert child.returncode == 0, child.stderr
    store.close()
    store.close()
    with pytest.raises(ValueError) as closed:
        store.apply(DAY.id, DISPATCHER, "closed", (Put(DAY),), CLOCK)
    assert closed.value.args[0].key == "kernel.store.closed"
    reopened = open_store(tmp_path, ())
    reopened.apply(DAY.id, DISPATCHER, "import", (Put(DAY),), CLOCK)
    reopened.save()


def test_directory_syncs_order_marker_publication_live_files_and_marker_removal(tmp_path, monkeypatch):
    from planner.kernel.runtime import store as storage

    root = tmp_path / "new" / "store"
    events = []
    sync, write, append, unlink = storage._sync_directory, storage._write_json, storage._append_jsonl, pathlib.Path.unlink

    def synced(path):
        events.append(("sync", path))
        sync(path)

    def written(path, data):
        write(path, data)
        events.append(("write", path))

    def appended(path, data):
        append(path, data)
        events.append(("append", path))

    def replaced(source, target):
        REPLACE(source, target)
        events.append(("replace", target))

    def removed(path, *args, **kwargs):
        unlink(path, *args, **kwargs)
        events.append(("remove", path))

    monkeypatch.setattr(storage, "_sync_directory", synced)
    monkeypatch.setattr(storage, "_write_json", written)
    monkeypatch.setattr(storage, "_append_jsonl", appended)
    monkeypatch.setattr(os, "replace", replaced)
    monkeypatch.setattr(pathlib.Path, "unlink", removed)
    store = open_store(root, ())
    assert ("sync", tmp_path) in events and ("sync", root.parent) in events
    store.apply(DAY.id, DISPATCHER, "import", (Put(DAY),), CLOCK)
    store.save()
    day_file = root / "days" / f"{DAY.id}.json"
    published = events.index(("replace", root / storage.COMMIT_MARK))
    assert ("sync", root) in events[:published]
    assert events[published + 1] == ("sync", root)
    replaced = events.index(("replace", day_file))
    assert events[replaced + 1] == ("sync", day_file.parent)
    removed = events.index(("remove", root / storage.COMMIT_MARK))
    assert published < replaced < removed
    assert events[removed + 1] == ("sync", root)
    events.clear()
    store.apply(DAY.id, DISPATCHER, "fact", (Put(PositionFact("e1", 36000, DEPOT)),), CLOCK)
    store.remember("r1", Committed(seq=2, day_id=DAY.id), DISPATCHER)
    store.save()
    published = events.index(("replace", root / storage.COMMIT_MARK))
    assert events[published + 1] == ("sync", root)
    for path in (root / "days" / f"{DAY.id}.journal.jsonl", root / storage.REPLIES_LOG):
        appended = events.index(("append", path))
        assert ("sync", path.parent) in events[published + 2:appended]
    removed = events.index(("remove", root / storage.COMMIT_MARK))
    assert events[removed + 1] == ("sync", root)


@pytest.mark.parametrize("cleanup_fails", [False, True])
def test_a_failed_marker_directory_sync_unpublishes_before_rolling_back(tmp_path, monkeypatch, cleanup_fails):
    from planner.kernel.runtime import store as storage

    store = open_store(tmp_path, ())
    store.apply(DAY.id, DISPATCHER, "import", (Put(DAY),), CLOCK)
    store.save()
    before, journal = disk(tmp_path), store.journal(DAY.id)
    sync = storage._sync_directory
    failed = False

    def interrupted(path):
        nonlocal failed
        if failed and cleanup_fails:
            raise OSError("marker removal directory sync failed")
        if (tmp_path / storage.COMMIT_MARK).exists() and not failed:
            failed = True
            raise OSError("marker directory sync failed")
        sync(path)

    store.apply(DAY.id, DISPATCHER, "change", (Put(Order("o1", None)),), CLOCK)
    with monkeypatch.context() as broken:
        broken.setattr(storage, "_sync_directory", interrupted)
        with pytest.raises(OSError):
            store.save()

    assert failed and disk(tmp_path) == before
    if cleanup_fails:
        with pytest.raises(ValueError) as closed:
            store.save()
        assert closed.value.args[0].key == "kernel.store.closed"
    else:
        assert store.journal(DAY.id) == journal
        store.save()
    store.close()
    reopened = open_store(tmp_path, ())
    assert reopened.journal(DAY.id) == journal
