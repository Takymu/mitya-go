from dataclasses import replace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from planner.api import lookup, plans
from planner.api import store as store_module
from planner.api.store import PlanRecord, PlanStore
from planner.core.models import Metrics, Plan, Point, Scenario


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store_module, "PLANS_DIR", tmp_path)
    store = PlanStore()
    monkeypatch.setattr(plans, "store", store)
    monkeypatch.setattr(lookup, "store", store)
    scenario = Scenario(id="test", name="Day", date="2026-10-20", office=Point(address="Office", lat=55.75, lon=37.6))
    metrics = Metrics(assigned=3, engineers_used=1, distance_total_km=4)
    baseline = Plan(id="p0001-base", scenario_id=scenario.id, kind="baseline", metrics=metrics)
    variants = [
        {"plan_id": id, "key": key, "title": key, "metrics": metrics.model_dump()}
        for id, key in (("p0001", "min_engineers"), ("p0002", "min_distance"))
    ]
    for id in ("p0001", "p0002"):
        store.put(PlanRecord(
            plan=Plan(id=id, scenario_id=scenario.id, metrics=metrics),
            scenario=scenario, baseline=baseline, variants=variants,
            selected_plan_id="p0001", family_id="p0001",
        ), make_current=False)
    store.select("p0001")
    app = FastAPI()
    app.include_router(plans.router)
    return TestClient(app), store


def test_rename_updates_plan_and_sibling_names_and_survives_reload(client):
    http, store = client
    original = store.get("p0002").plan.model_copy(deep=True)

    response = http.patch("/api/plans/p0002", json={"name": "  Новый план  "})

    assert response.status_code == 200
    assert response.json()["optimized"] == original.model_copy(update={"name": "Новый план"}).model_dump(mode="json")
    assert response.json()["variants"][1]["name"] == "Новый план"
    reloaded = PlanStore()
    assert reloaded.get("p0002").plan.name == "Новый план"
    assert reloaded.get("p0001").variants[1]["name"] == "Новый план"
    assert reloaded.current("test").id == "p0001"


@pytest.mark.parametrize("name", ["", "   ", "a" * 81, None])
def test_rename_rejects_invalid_names(client, name):
    http, store = client
    assert http.patch("/api/plans/p0002", json={"name": name}).status_code == 422
    assert store.get("p0002").plan.name == ""


def test_delete_removes_plan_and_sibling_references_but_preserves_active_execution(client):
    http, store = client

    response = http.delete("/api/plans/p0002")

    assert response.status_code == 200
    assert response.json() == {"deleted": "p0002"}
    assert not store.has("p0002")
    reloaded = PlanStore()
    assert not reloaded.has("p0002")
    assert reloaded.current("test").id == "p0001"
    assert [item["plan_id"] for item in reloaded.get("p0001").variants] == ["p0001"]
    assert http.delete("/api/plans/p0002").status_code == 404


def test_delete_preserves_the_selected_plan_and_parent_dependencies(client):
    http, store = client
    assert http.delete("/api/plans/p0001").status_code == 409
    parent = store.get("p0002")
    child = parent.plan.model_copy(update={"id": "p0003", "parent_plan_id": parent.id})
    store.put(replace(parent, plan=child), make_current=False)

    assert http.delete("/api/plans/p0002").status_code == 409
    assert store.has("p0001") and store.has("p0002") and store.has("p0003")


def test_baseline_is_materialized_once_as_an_ordinary_readable_plan_without_selecting_it(client):
    http, store = client
    expected = store.get("p0001").baseline.model_dump(mode="json")

    response = http.post("/api/plans/p0001/baseline")

    assert response.status_code == 200
    assert response.json()["optimized"] == expected
    assert http.get("/api/plans/p0001-base").json()["optimized"] == expected
    assert http.post("/api/plans/p0001-base/baseline").json()["optimized"] == expected
    assert store.current("test").id == "p0001"
    assert PlanStore().get("p0001-base").plan.model_dump(mode="json") == expected
    assert http.delete("/api/plans/p0001-base").status_code == 409


def test_plan_actions_reject_unknown_ids(client):
    http, _ = client
    assert http.patch("/api/plans/missing", json={"name": "New"}).status_code == 404
    assert http.delete("/api/plans/missing").status_code == 404
    assert http.post("/api/plans/missing/baseline").status_code == 404
