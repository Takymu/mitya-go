import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from planner.api import saved, saved_routes
from planner.core.models import Metrics, Plan, Point, Scenario
from planner.core.persistence import write_json


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(saved, "SAVED_DIR", tmp_path)
    app = FastAPI()
    app.include_router(saved_routes.router)
    return TestClient(app)


def test_rename_saved_changes_only_the_name_and_keeps_the_id(client, tmp_path):
    entry = {
        "id": "s01234567",
        "name": "Morning",
        "saved_at": "2026-10-20T08:00:00+03:00",
        "scenario_id": "demo",
        "plan": {"id": "p1", "metrics": Metrics(assigned=3).model_dump()},
        "variants": [{"plan_id": "p1", "title": "Original"}],
        "siblings": [{"plan": {"id": "p2"}}],
    }
    path = tmp_path / "s01234567.json"
    write_json(path, entry)

    response = client.patch("/api/saved/s01234567", json={"name": "  Новый план  "})

    assert response.status_code == 200
    assert response.json()["id"] == entry["id"]
    assert response.json()["name"] == "Новый план"
    assert response.json()["metrics"] == entry["plan"]["metrics"]
    assert json.loads(path.read_text()) == {**entry, "name": "Новый план"}
    assert saved.listing()[0].name == "Новый план"


@pytest.mark.parametrize("name", ["", "   ", "a" * 81, None])
def test_rename_saved_rejects_invalid_names(client, name):
    assert client.patch("/api/saved/s01234567", json={"name": name}).status_code == 422


@pytest.mark.parametrize("id", ["s01234567", "invalid"])
def test_rename_saved_rejects_missing_or_invalid_ids(client, id):
    assert client.patch(f"/api/saved/{id}", json={"name": "New"}).status_code == 404


def snapshot(tmp_path):
    scenario = Scenario(id="test", name="Day", date="2026-10-20", office=Point(address="Office", lat=55.75, lon=37.6))
    plan = Plan(id="p1", scenario_id="test", metrics=Metrics(assigned=3, distance_total_km=4))
    entry = {
        "id": "s01234567", "name": "Original", "saved_at": "2026-10-20T08:00:00+03:00", "scenario_id": scenario.id,
        "plan": plan.model_dump(mode="json"), "scenario": scenario.model_dump(mode="json"),
        "baseline": None, "variants": [], "siblings": [{"plan": {"id": "p2"}}], "schema_version": 2,
    }
    write_json(tmp_path / "s01234567.json", entry)
    return entry


def test_copy_saved_preserves_an_independent_snapshot_without_loading_it(client, tmp_path, monkeypatch):
    entry = snapshot(tmp_path)
    monkeypatch.setattr(saved.store, "put", lambda *args, **kwargs: pytest.fail("The snapshot must stay outside the active store"))
    monkeypatch.setattr(saved.store, "select", lambda *args, **kwargs: pytest.fail("The active selection must not change"))

    response = client.post("/api/saved/s01234567/copy", json={"name": "  Копия  "})

    assert response.status_code == 200
    copy = response.json()
    assert copy["id"] != entry["id"]
    assert copy["name"] == "Копия"
    copied = json.loads((tmp_path / f"{copy['id']}.json").read_text())
    assert copied == {**entry, "id": copy["id"], "name": "Копия", "saved_at": copy["saved_at"]}
    assert json.loads((tmp_path / "s01234567.json").read_text()) == entry
    saved.delete(entry["id"])
    assert saved.listing()[0].id == copy["id"]


def test_export_saved_uses_the_snapshot_without_loading_or_selecting_it(client, tmp_path, monkeypatch):
    entry = snapshot(tmp_path)
    monkeypatch.setattr(saved.store, "put", lambda *args, **kwargs: pytest.fail("Export must not restore the snapshot"))
    monkeypatch.setattr(saved.store, "select", lambda *args, **kwargs: pytest.fail("Export must not select a plan"))

    response = client.get("/api/saved/s01234567/export")

    assert response.status_code == 200
    body = response.json()
    assert body["сценарий"] == "Day"
    assert body["дата"] == "2026-10-20"
    assert body["итого"]["назначено_заявок"] == 3
    assert body["итого"]["суммарный_пробег_км"] == 4
    assert body["исполнители"] == []
    assert json.loads((tmp_path / "s01234567.json").read_text()) == entry


@pytest.mark.parametrize("name", ["", "   ", "a" * 81, None])
def test_copy_saved_rejects_invalid_names(client, name):
    assert client.post("/api/saved/s01234567/copy", json={"name": name}).status_code == 422


@pytest.mark.parametrize("id", ["s01234567", "invalid"])
def test_copy_and_export_saved_reject_missing_ids(client, id):
    assert client.post(f"/api/saved/{id}/copy", json={"name": "Copy"}).status_code == 404
    assert client.get(f"/api/saved/{id}/export").status_code == 404


def test_preview_materializes_comparable_snapshot_without_changing_current_execution(client, tmp_path, monkeypatch):
    from planner.api import lookup
    from planner.api import store as store_module
    from planner.api.store import PlanRecord, PlanStore

    monkeypatch.setattr(store_module, "PLANS_DIR", tmp_path / "plans")
    store = PlanStore()
    monkeypatch.setattr(store_module, "store", store)
    monkeypatch.setattr(saved, "store", store)
    monkeypatch.setattr(lookup, "store", store)
    entry = snapshot(tmp_path)
    entry["siblings"] = []
    entry["baseline"] = Plan(id="p-base", scenario_id="test", kind="baseline", metrics=Metrics(assigned=1)).model_dump(mode="json")
    write_json(tmp_path / "s01234567.json", entry)
    scenario = Scenario.model_validate(entry["scenario"])
    active = PlanRecord(plan=Plan(id="p-current", scenario_id="test", metrics=Metrics(assigned=5)), scenario=scenario)
    store.put(active)
    current = dict(store._index()["scenarios"])
    selected = store._index()["selected"][active.family_id]
    monkeypatch.setattr(store, "select", lambda *args, **kwargs: pytest.fail("Preview must not select a plan"))

    response = client.post("/api/saved/s01234567/preview")

    assert response.status_code == 200
    body = response.json()
    preview = store.get(body["optimized"]["id"])
    assert preview.id not in (active.id, entry["plan"]["id"])
    assert body["optimized"]["metrics"]["assigned"] == 3
    assert body["baseline"]["metrics"]["assigned"] == 1
    assert store.current("test").plan.metrics.assigned == 5
    assert store._index()["scenarios"] == current
    assert store._index()["selected"][active.family_id] == selected
    assert store.get(active.id).selected_plan_id == active.id
    assert json.loads((tmp_path / "s01234567.json").read_text()) == entry


def test_preview_rejects_a_missing_snapshot(client):
    assert client.post("/api/saved/s01234567/preview").status_code == 404
