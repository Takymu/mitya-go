from concurrent.futures import ThreadPoolExecutor
from threading import Event, RLock, current_thread

import pytest

from planner.api import saved
from planner.core.models import Metrics
from planner.core.persistence import write_json


@pytest.mark.parametrize("first", ["rename", "delete"])
def test_saved_rename_and_delete_share_one_critical_section(tmp_path, monkeypatch, first):
    monkeypatch.setattr(saved, "SAVED_DIR", tmp_path)
    saved_id = "s01234567"
    path = tmp_path / f"{saved_id}.json"
    write_json(path, {
        "id": saved_id,
        "name": "Original",
        "saved_at": "2026-10-20T08:00:00+03:00",
        "scenario_id": "demo",
        "plan": {"id": "p1", "metrics": Metrics().model_dump()},
    })
    entered, attempted, resume = Event(), Event(), Event()
    lock = RLock()
    read = saved._read
    saved_path = saved._path

    class ObservedLock:
        def __enter__(self):
            if current_thread().name.startswith("second"):
                attempted.set()
            lock.acquire()

        def __exit__(self, *args):
            lock.release()

    def pause():
        entered.set()
        assert resume.wait(5)

    def paused_read(id):
        entry = read(id)
        if first == "rename":
            pause()
        return entry

    def paused_path(id):
        result = saved_path(id)
        if first == "delete" and not entered.is_set():
            pause()
        return result

    monkeypatch.setattr(saved.store, "lock", ObservedLock())
    monkeypatch.setattr(saved, "_read", paused_read)
    monkeypatch.setattr(saved, "_path", paused_path)
    rename = lambda: saved.rename(saved_id, "Renamed")
    delete = lambda: saved.delete(saved_id)
    operations = (rename, delete) if first == "rename" else (delete, rename)

    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="first") as before:
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="second") as after:
            one = before.submit(operations[0])
            assert entered.wait(5)
            two = after.submit(operations[1])
            try:
                assert attempted.wait(5)
            finally:
                resume.set()
            one.result(timeout=5)
            if first == "rename":
                two.result(timeout=5)
            else:
                with pytest.raises(KeyError):
                    two.result(timeout=5)

    assert not path.exists()
    assert saved.listing() == []
