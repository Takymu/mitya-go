import time
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from planner.api import kernel
from planner.api.app import app
from planner.kernel.runtime import loader


@pytest.fixture
def utc_host(monkeypatch):
    if not hasattr(time, "tzset"):
        class UtcHost(datetime):
            @classmethod
            def now(cls, tz=None):
                from datetime import timezone
                utc = datetime.now(timezone.utc)
                return utc.astimezone(tz) if tz else utc.replace(tzinfo=None)

        monkeypatch.setattr(kernel, "datetime", UtcHost)
        yield
        return
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def test_the_app_serves_the_kernel_next_to_the_existing_routes():
    client = TestClient(app, headers={"X-Session": "s1"})

    health = client.get("/api/health")
    settings = client.post("/api/queries/kernel.settings", json={})
    plugins = client.get("/api/plugins")

    assert health.status_code == settings.status_code == plugins.status_code == 200
    assert settings.json()["kernel_schema"]["title"] == "KernelSettings"


def test_the_kernel_clock_runs_on_moscow_time_on_a_utc_host(utc_host):
    assert datetime.fromisoformat(kernel.now()).utcoffset() == timedelta(hours=3)


def test_the_registry_cache_folds_repeated_ids_and_forgets_old_sets(monkeypatch, tmp_path):
    loads = []
    load = loader.load
    monkeypatch.setattr(kernel, "KERNEL_DIR", tmp_path)
    monkeypatch.setattr(loader, "load", lambda plugins, *rest: loads.append(plugins) or load(plugins, *rest))
    registry = kernel.runtime().registry

    registry(("x0", "x0"))
    registry(("x0",))
    for index in range(1, kernel.REGISTRIES + 1):
        registry((f"x{index}",))
    registry(("x0",))

    assert loads[:2] == [loader.deployer_layer().plugins, ("x0",)] and loads[-1] == ("x0",)


def test_an_unreadable_kernel_store_leaves_the_kernel_routes_off(monkeypatch, tmp_path):
    (tmp_path / "store").mkdir()
    (tmp_path / "store" / "store.json").write_text('{"schema": 999, "records": []}', encoding="utf-8")
    monkeypatch.setattr(kernel, "KERNEL_DIR", tmp_path)

    assert kernel.router().routes == []
