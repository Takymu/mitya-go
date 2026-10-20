from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from fastapi import HTTPException

from planner.api import geometry_routes
from planner.api.store import PlanRecord
from planner.core import geometry
from planner.core.models import Plan
from planner.core.validate import evaluate


@pytest.fixture
def pending_geometry(toy, toy_geo, isolated_store, monkeypatch):
    routes, _ = evaluate(toy_geo, {toy.engineers[0].id: ["A"]})
    current = PlanRecord(plan=Plan(id="current", scenario_id=toy.id), scenario=toy)
    pending = PlanRecord(plan=Plan(id="pending", scenario_id=toy.id, routes=routes), scenario=toy, family_id=current.id)
    isolated_store.put(current)
    isolated_store.put(pending)
    started, resume = Event(), Event()
    path = [[55.7, 37.7], [55.71, 37.71], [55.72, 37.72]]

    def build(*args, **kwargs):
        started.set()
        assert resume.wait(5)
        return geometry.PlanGeometry(available=True, legs={toy.engineers[0].id: [path]})

    monkeypatch.setattr(geometry, "build", build)
    return pending, started, resume, path


def test_geometry_does_not_restore_a_plan_deleted_while_loading(pending_geometry, isolated_store):
    pending, started, resume, _ = pending_geometry
    with ThreadPoolExecutor(max_workers=1) as pool:
        response = pool.submit(geometry_routes.plan_geometry, pending.id, None)
        try:
            assert started.wait(5)
            isolated_store.delete(pending.id)
        finally:
            resume.set()
        with pytest.raises(HTTPException) as error:
            response.result(timeout=5)

    assert error.value.status_code == 404
    assert not isolated_store.has(pending.id)
    with pytest.raises(KeyError):
        isolated_store.get(pending.id)


def test_geometry_updates_the_current_record_without_overwriting_a_replacement(pending_geometry, isolated_store):
    pending, started, resume, path = pending_geometry
    with ThreadPoolExecutor(max_workers=1) as pool:
        response = pool.submit(geometry_routes.plan_geometry, pending.id, None)
        try:
            assert started.wait(5)
            replacement = PlanRecord(plan=pending.plan.model_copy(deep=True), scenario=pending.scenario)
            replacement.plan.name = "Новое имя"
            isolated_store.put(replacement)
        finally:
            resume.set()
        assert response.result(timeout=5)["available"]

    assert isolated_store.get(pending.id) is replacement
    assert replacement.plan.name == "Новое имя"
    assert replacement.plan.routes[0].stops[0].travel_path == path
