import threading
from concurrent.futures import ThreadPoolExecutor

import httpx

from planner.kernel.runtime import commands
from planner.kernel.runtime.read import answer
from tests.plugins.field_sim.kernel import selected_plan
from tests.plugins.travel_roads.kernel import DAY, DISPATCHER, FakeOsrm, make_runtime


def test_display_http_releases_the_command_queue_and_store_lock(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, {"travel-basic": {"external_shapes": True}})
    plan = selected_plan(runtime)
    started = threading.Event()
    resume = threading.Event()
    server = FakeOsrm()

    def fetch(url, params, timeout):
        started.set()
        assert resume.wait(2)
        return server(url, params, timeout)

    monkeypatch.setattr(httpx, "get", fetch)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(
            answer, runtime, DISPATCHER, "kernel.paths",
            {"day_id": DAY.id, "plan_id": plan.id, "engineer_ids": ["e2"]},
        )
        try:
            assert started.wait(2)
            assert commands._QUEUE.acquire(blocking=False)
            commands._QUEUE.release()
            assert runtime.store.lock.acquire(blocking=False)
            runtime.store.lock.release()
            assert runtime.store.records(DAY.id).get(type(plan), plan.id) is not None
        finally:
            resume.set()
        found = pending.result(timeout=2)

    assert found.legs["e2"] and not any(found.estimated["e2"])
    assert len(server.urls) == 1
