import json
from dataclasses import replace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from planner.api import kernel, scenarios
from planner.core.models import Scenario
from planner.ingest import store as scenario_store
from planner.kernel.records import Day, Plan
from planner.kernel.runtime.store import open_store

from tests.plugins.data_beeline.test_kernel import PLUGINS, runtime
from tests.plugins.data_beeline.test_scenario import DATA


@pytest.mark.parametrize("invalid", ["day-id", "order-id", "schema"])
def test_incompatible_upload_is_rejected_before_saving(runtime, tmp_path, monkeypatch, invalid):
    monkeypatch.setattr(kernel, "ACTIVE", runtime)
    monkeypatch.setattr(scenario_store, "SCENARIOS_DIR", tmp_path / "uploads")
    payload = json.loads((DATA / "scenarios" / "stage2-demo.json").read_bytes())
    if invalid == "day-id":
        payload["id"] = "my day"
    elif invalid == "order-id":
        payload["orders"][0]["id"] = "bad:order"
    else:
        payload["orders"][0]["duration_min"] = 1500
    Scenario.model_validate(payload)
    app = FastAPI()
    app.include_router(scenarios.router)

    response = TestClient(app).post(
        "/api/scenarios/upload",
        files={"synthetic": ("day.json", json.dumps(payload).encode(), "application/json")},
    )

    assert response.status_code == 422, response.text
    assert "ядром" in response.json()["detail"]
    assert not list((tmp_path / "uploads").glob("*.json"))


def test_upload_validates_kernel_compatibility_even_when_kernel_is_off(tmp_path, monkeypatch):
    monkeypatch.setattr(kernel, "ACTIVE", None)
    monkeypatch.setattr(scenario_store, "SCENARIOS_DIR", tmp_path / "uploads")
    payload = json.loads((DATA / "scenarios" / "stage2-demo.json").read_bytes())
    payload["id"] = "my day"
    app = FastAPI()
    app.include_router(scenarios.router)

    response = TestClient(app).post(
        "/api/scenarios/upload",
        files={"synthetic": ("day.json", json.dumps(payload).encode(), "application/json")},
    )

    assert response.status_code == 422
    assert not list((tmp_path / "uploads").glob("*.json"))


def test_incompatible_saved_scenarios_leave_kernel_routes_available_after_restart(runtime, tmp_path, monkeypatch):
    monkeypatch.setattr(kernel, "ACTIVE", None)
    scenario_dir = tmp_path / "data" / "scenarios"
    scenario_dir.mkdir(parents=True)
    good = (DATA / "scenarios" / "stage2-demo.json").read_bytes()
    invalid = json.loads(good)
    invalid["id"] = "my day"
    (scenario_dir / "a-invalid-id.json").write_text(json.dumps(invalid))
    (scenario_dir / "b-invalid-json.json").write_text("{")
    (scenario_dir / "stage2-demo.json").write_bytes(good)
    monkeypatch.setattr(kernel, "DATA_DIR", scenario_dir.parent)
    active = runtime
    before = None

    for _ in range(2):
        monkeypatch.setattr(kernel, "runtime", lambda: active)
        app = FastAPI()
        app.include_router(kernel.router())
        with TestClient(app) as client:
            assert client.post("/api/queries/kernel.settings", json={}).status_code == 200
            assert [today.id for today in active.store.days()] == ["stage2-demo"]
            assert active.store.records("stage2-demo").get(Day, "stage2-demo") is not None
            [baseline] = active.store.records("stage2-demo").all(Plan)
            if before is None:
                before = baseline
            assert baseline == before
        active = replace(runtime, store=open_store(tmp_path / "store", runtime.registry(PLUGINS).record_types()))
    active.store.close()
