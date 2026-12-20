from dataclasses import replace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from planner.api import kernel, scenarios
from planner.ingest import store as scenario_store
from planner.kernel.records import Plan
from planner.kernel.runtime.store import open_store

from tests.plugins.data_beeline.test_kernel import PLUGINS, runtime
from tests.plugins.data_beeline.test_scenario import DATA


def test_first_start_persists_one_baseline_per_builtin_day_and_restart_keeps_it(runtime, tmp_path, monkeypatch):
    scenario_dir = tmp_path / "data" / "scenarios"
    scenario_dir.mkdir(parents=True)
    for name in ("demo", "stage2-demo"):
        (scenario_dir / f"{name}.json").write_bytes((DATA / "scenarios" / f"{name}.json").read_bytes())
    monkeypatch.setattr(kernel, "DATA_DIR", scenario_dir.parent)

    kernel.bootstrap(runtime)

    days = runtime.store.days()
    before = {today.id: runtime.store.records(today.id).all(Plan) for today in days}
    assert set(before) == {"demo", "stage2-demo"}
    assert all(len(plans) == 1 and plans[0].name == "Базовый" and plans[0].status == "draft" for plans in before.values())
    runtime.store.close()
    store = open_store(tmp_path / "store", runtime.registry(PLUGINS).record_types())
    try:
        kernel.bootstrap(replace(runtime, store=store))

        assert {today.id: store.records(today.id).all(Plan) for today in store.days()} == before
    finally:
        store.close()


def test_legacy_upload_immediately_creates_a_kernel_day_with_one_baseline(runtime, tmp_path, monkeypatch):
    monkeypatch.setattr(kernel, "ACTIVE", runtime)
    monkeypatch.setattr(scenario_store, "SCENARIOS_DIR", tmp_path / "uploads")
    app = FastAPI()
    app.include_router(scenarios.router)

    with TestClient(app) as client:
        response = client.post(
            "/api/scenarios/upload",
            files={"synthetic": ("day.json", (DATA / "scenarios" / "stage2-demo.json").read_bytes(), "application/json")},
        )

    assert response.status_code == 200, response.text
    today = next(today for today in runtime.store.days() if today.id == response.json()["id"])
    [baseline] = runtime.store.records(today.id).all(Plan)
    assert (baseline.name, baseline.engine, baseline.status) == ("Базовый", "engine-baseline@1.0.0", "draft")
    assert runtime.store.cached(baseline.id, baseline.version).violations == ()
