import errno
import json
import os
import pathlib
import threading

import pytest
from planner.kernel.changes import Actor, Committed, Put
from planner.kernel.records import Day, Event, Order, Plan, PositionFact
from planner.kernel.runtime.store import open_store

from tests.kernel.runtime import test_compute_operation as compute_operation
from tests.kernel.runtime import test_end_to_end as end_to_end
from tests.kernel.runtime.test_compute_operation import computed
from tests.kernel.runtime.test_end_to_end import CLOCK, DAY, DEPOT, DISPATCHER, PLUGINS, move_call, stored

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


def test_a_failed_save_keeps_what_other_threads_have_not_saved_yet(tmp_path, monkeypatch):
    store = open_store(tmp_path, ())
    store.apply(DAY.id, DISPATCHER, "kernel.import", (Put(DAY),), CLOCK)
    store.save()
    late = Event("late-e1", 600, "order-added", {"order_id": "o1"})
    compute = threading.Thread(target=store.apply, args=(DAY.id, DISPATCHER, "kernel.event", (Put(late),), CLOCK))
    compute.start()
    compute.join()
    store.apply(DAY.id, DISPATCHER, "toy-edit.add", (Put(Order("o1", None)),), CLOCK)
    refuse_replace(monkeypatch)

    with pytest.raises(OSError):
        store.save()

    assert [entry.action for entry in store.journal(DAY.id)] == ["kernel.import", "kernel.event"]
    assert store.records(DAY.id).get(Event, late.id) == late and store.records(DAY.id).get(Order, "o1") is None


def test_an_entry_after_a_rolled_back_one_is_numbered_after_the_last_one(tmp_path, monkeypatch):
    store = open_store(tmp_path, ())
    store.apply(DAY.id, DISPATCHER, "kernel.import", (Put(DAY),), CLOCK)
    store.apply(DAY.id, DISPATCHER, "toy-edit.add", (Put(Order("o1", None)),), CLOCK)
    late = Event("late-e1", 600, "order-added", {"order_id": "o2"})
    compute = threading.Thread(target=store.apply, args=(DAY.id, DISPATCHER, "kernel.event", (Put(late),), CLOCK))
    compute.start()
    compute.join()
    with monkeypatch.context() as broken:
        refuse_replace(broken)
        with pytest.raises(OSError):
            store.save()

    entry = store.apply(DAY.id, DISPATCHER, "toy-edit.add", (Put(Order("o3", None)),), CLOCK)

    assert [(item.seq, item.action) for item in store.journal(DAY.id)] == [(3, "kernel.event"), (4, "toy-edit.add")]
    assert entry.seq == 4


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

    reopened = open_store(tmp_path, ())
    assert [entry.action for entry in reopened.journal(DAY.id)] == ["toy-edit.add", "after:event"]
    assert reopened.records(DAY.id).all(PositionFact) == (PositionFact("e1", 36000, DEPOT),)


def test_a_retried_compute_whose_reply_was_not_saved_answers_with_the_saved_plan(
    runtime, selected, client, monkeypatch
):
    with monkeypatch.context() as broken:
        refuse_saves_after_the_first(broken, runtime.store)
        failed = computed(client)

    retried = computed(client)

    assert failed["state"] == "failed" and retried["state"] == "done"
    assert plan_ids(client) == {selected.id, json.loads(retried["result"])["plan_id"]}


def test_a_save_cut_between_two_file_replacements_is_whole_in_memory_and_after_a_restart(
    runtime, selected, client, monkeypatch, tmp_path
):
    with monkeypatch.context() as broken:
        refuse_the_second_replace(broken)
        response = client.post("/api/commands", content=move_call(selected).model_dump_json())

    reopened = open_store(tmp_path / "store", runtime.registry(PLUGINS).record_types())
    assert response.status_code == 200 and response.json()["version"] == selected.version + 1
    assert stored(runtime, selected.id).version == selected.version + 1
    assert reopened.records(DAY.id).get(Plan, selected.id).version == selected.version + 1
    assert reopened.journal(DAY.id) == runtime.store.journal(DAY.id)
    assert reopened.reply("r1", DISPATCHER) == Committed.model_validate(response.json())
