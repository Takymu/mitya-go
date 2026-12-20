"""Фоновые расчёты ограничены и повторяют завершение подписчикам."""

from threading import Event, Thread

import pytest
from fastapi import HTTPException
from pydantic import BaseModel

from planner.api import jobs as jobs_module
from planner.api.jobs import JobRegistry, PlanningJob


class Result(BaseModel):
    value: int = 3


def test_legacy_jobs_reject_excess_active_work():
    registry = JobRegistry()
    release = Event()

    def work(progress):
        assert release.wait(5)
        return Result()

    try:
        for _ in range(2):
            registry.submit(work)
        with pytest.raises(HTTPException) as error:
            registry.submit(work)
        assert error.value.status_code == 429
        assert len(registry._jobs) == 2
    finally:
        release.set()
        for job in list(registry._jobs.values()):
            assert job.events.get(timeout=5)[0] == "done"


def test_completed_legacy_jobs_have_bounded_retention():
    registry = JobRegistry()
    ids = []
    for _ in range(18):
        job_id = registry.submit(lambda progress: Result())
        assert registry.get(job_id).events.get(timeout=5)[0] == "done"
        ids.append(job_id)
    assert registry.get(ids[-1])
    assert len(registry._jobs) == 16
    with pytest.raises(KeyError):
        registry.get(ids[0])


def test_completed_legacy_jobs_expire(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(jobs_module, "monotonic", lambda: now[0])
    registry = JobRegistry()
    job_id = registry.submit(lambda progress: Result())
    assert registry.get(job_id).events.get(timeout=5)[0] == "done"
    now[0] += 901
    with pytest.raises(KeyError):
        registry.get(job_id)


def test_legacy_progress_retention_is_bounded_and_keeps_terminal_event():
    job = PlanningJob()
    for index in range(200):
        job.progress({"variant": str(index)})
    assert job.events.qsize() <= 64
    job.run(lambda progress: Result())
    assert list(job.stream())[-1].startswith("event: done\n")


def test_legacy_terminal_event_is_replayed_after_stream_disconnect():
    job = PlanningJob()
    job.run(lambda progress: Result())
    first = list(job.stream())
    received = []
    finished = Event()

    def read():
        received.extend(job.stream())
        finished.set()

    reader = Thread(target=read, daemon=True)
    reader.start()
    try:
        assert finished.wait(1)
        assert received == first
    finally:
        if not finished.is_set():
            job.events.put(("done", Result().model_dump()))
        reader.join(timeout=2)


def test_legacy_subscribers_receive_independent_event_streams():
    job = PlanningJob()
    job.progress({"assigned": 1})
    received = [[], []]
    finished = [Event(), Event()]

    def read(index):
        received[index].extend(job.stream())
        finished[index].set()

    readers = [Thread(target=read, args=(index,), daemon=True) for index in range(2)]
    for reader in readers:
        reader.start()
    job.run(lambda progress: Result())
    try:
        assert all(done.wait(1) for done in finished)
        assert received[0] == received[1]
        assert received[0][0].startswith("event: progress\n")
        assert received[0][-1].startswith("event: done\n")
    finally:
        for done in finished:
            if not done.is_set():
                job.events.put(("done", Result().model_dump()))
        for reader in readers:
            reader.join(timeout=2)
