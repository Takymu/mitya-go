import httpx
import pytest
from fastapi.testclient import TestClient
from planner.api.app import app
from planner.api.store import PlanRecord
from planner.core import geometry
from planner.core.models import Plan, Point
from planner.core.validate import evaluate

from tests.plugins.travel_roads.kernel import FakeOsrm


@pytest.fixture
def working(toy, toy_geo, isolated_store, monkeypatch, tmp_path):
    first, second = toy.engineers[:2]
    routes, _ = evaluate(toy_geo, {first.id: ["A"], second.id: ["B"]})
    plan = Plan(id="geometry-batches", scenario_id=toy.id, routes=routes)
    plan.routes_by_engineer[first.id].stops[0].travel_origin = Point(address="текущая точка", lat=55.705, lon=37.715)
    isolated_store.put(PlanRecord(plan=plan, scenario=toy))
    monkeypatch.setattr(geometry, "CACHE_DIR", tmp_path / "cache")
    server = FakeOsrm()
    monkeypatch.setattr(httpx, "get", server)
    return TestClient(app), plan, server


@pytest.mark.parametrize("selection", [None, (0,), (0, 1), (99,)])
def test_plan_geometry_batches_keep_diverted_origins_and_skip_other_routes(working, selection):
    client, plan, server = working
    ids = [route.engineer_id for route in plan.routes]
    wanted = ids if selection is None else [ids[index] if index < len(ids) else "missing" for index in selection]
    params = [] if selection is None else [("engineer_ids", engineer_id) for engineer_id in wanted]
    untouched = {route.engineer_id: route.model_dump() for route in plan.routes if route.engineer_id not in wanted}

    response = client.get(f"/api/plans/{plan.id}/geometry", params=params)

    assert response.status_code == 200, response.text
    answer = response.json()
    selected = set(wanted) & set(ids)
    assert set(answer["legs"]) == selected
    assert set(answer["routes"]) == selected
    assert len(server.urls) == len(selected) + (ids[0] in selected)
    assert all(plan.routes_by_engineer[key].model_dump() == before for key, before in untouched.items())
    if ids[0] in selected:
        stop = plan.routes_by_engineer[ids[0]].stops[0]
        assert answer["legs"][ids[0]][0][0] == list(stop.travel_origin.coords)
        assert stop.travel_path[0] == list(stop.travel_origin.coords)
        assert stop.path_source == "road"


def test_an_empty_geometry_batch_does_not_request_routes(working, toy_geo):
    _, plan, server = working

    result = geometry.build(toy_geo, plan, engineer_ids=[])

    assert result.legs == {} and result.routes == {}
    assert server.urls == []
