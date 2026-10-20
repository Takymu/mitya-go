"""Проверки границ доверия HTTP API."""

import asyncio

import httpx
import pytest

from planner.api.app import app


def request(method, path, *, base_url="http://testserver", **kwargs):
    async def send():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=base_url) as client:
            return await client.request(method, path, **kwargs)
    return asyncio.run(send())


@pytest.mark.parametrize("origin", ["https://foreign.example", "null", "http://localhost:5174"])
def test_foreign_browser_origin_cannot_mutate(origin):
    response = request("POST", "/api/plans", json={}, headers={"Origin": origin})
    assert response.status_code == 403
    assert "access-control-allow-origin" not in response.headers


def test_foreign_multipart_is_rejected_before_upload_processing():
    response = request(
        "POST",
        "/api/scenarios/upload",
        files={"synthetic": ("orders.csv", b"invalid")},
        headers={"Origin": "https://foreign.example"},
    )
    assert response.status_code == 403


@pytest.mark.parametrize("origin", [None, "http://testserver", "http://localhost:5173", "http://127.0.0.1:5173"])
def test_same_origin_development_and_nonbrowser_mutations_reach_validation(origin):
    response = request("POST", "/api/plans", json={}, headers={"Origin": origin} if origin else {})
    assert response.status_code == 422


def test_proxy_public_same_origin_reaches_validation():
    response = request("POST", "/api/plans", base_url="https://dispatcher.example", json={}, headers={"Origin": "https://dispatcher.example"})
    assert response.status_code == 422


def test_forwarded_host_cannot_authorize_foreign_origin():
    response = request(
        "POST",
        "/api/plans", json={},
        headers={"Origin": "https://foreign.example", "X-Forwarded-Host": "foreign.example", "X-Forwarded-Proto": "https"},
    )
    assert response.status_code == 403


@pytest.mark.parametrize("origin", ["http://localhost:5173", "http://127.0.0.1:5173"])
def test_development_cors_preflight_is_allowed(origin):
    response = request(
        "OPTIONS",
        "/api/plans", headers={"Origin": origin, "Access-Control-Request-Method": "POST"},
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin


def test_foreign_browser_cannot_read_api_through_cors():
    response = request("GET", "/api/health", headers={"Origin": "https://foreign.example"})
    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers
    preflight = request(
        "OPTIONS",
        "/api/plans", headers={"Origin": "https://foreign.example", "Access-Control-Request-Method": "POST"},
    )
    assert preflight.status_code == 400


@pytest.mark.parametrize("http_status", [None, 403])
def test_geometry_reports_provider_without_upstream_credentials(toy, toy_geo, monkeypatch, http_status):
    from planner.core import baseline, geometry

    url = "https://username:password@router.example/private?apikey=secret-token"
    error = ValueError(f"invalid response from {url}")
    if http_status is not None:
        upstream = httpx.Response(http_status, request=httpx.Request("GET", url))
        error = httpx.HTTPStatusError(f"failed {url}", request=upstream.request, response=upstream)

    def fail(*args):
        raise error

    monkeypatch.setattr(geometry, "route_payload", fail)
    result = geometry.build(toy_geo, baseline.plan(toy, toy_geo), url)
    assert result.source == "osrm"
    assert result.errors
    assert type(error).__name__ in " ".join(result.errors)
    public = result.source + " ".join(result.errors)
    for secret in ("username", "password", "router.example", "apikey", "secret-token", "https://"):
        assert secret not in public


@pytest.mark.parametrize("model", ["PlanRequest", "LegsRequest"])
@pytest.mark.parametrize("engineer_count", [-1, 0, 201])
def test_legacy_engineer_counts_are_bounded(model, engineer_count):
    from pydantic import ValidationError
    from planner.api import schemas

    with pytest.raises(ValidationError):
        getattr(schemas, model)(scenario_id="demo", routes={}, engineer_count=engineer_count)


@pytest.mark.parametrize("model", ["PlanRequest", "LegsRequest"])
@pytest.mark.parametrize("engineer_count", [None, 1, 200])
def test_supported_legacy_engineer_counts_are_accepted(model, engineer_count):
    from planner.api import schemas

    assert getattr(schemas, model)(scenario_id="demo", routes={}, engineer_count=engineer_count).engineer_count == engineer_count


@pytest.mark.parametrize("field,limit", [("orders", 1000), ("engineers", 200), ("events", 1000)])
def test_legacy_scenario_collections_are_bounded(toy, field, limit):
    from pydantic import ValidationError
    from planner.core.models import Scenario

    payload = toy.model_dump(mode="json")
    item = payload[field][0] if payload[field] else {"type": "cancel_order", "time": "10:00", "order_id": "A"}
    payload[field] = [item] * (limit + 1)
    with pytest.raises(ValidationError):
        Scenario.model_validate(payload)
    payload[field].pop()
    assert len(getattr(Scenario.model_validate(payload), field)) == limit


@pytest.mark.parametrize("event_type", ["new_order", "urgent_order"])
def test_legacy_scenario_bounds_initial_and_event_order_pool(toy, event_type):
    from pydantic import ValidationError
    from planner.core.models import Scenario

    payload = toy.model_dump(mode="json")
    event = {"type": event_type, "time": "10:00", "order": payload["orders"][0]}
    payload["events"] = [event] * (1000 - len(payload["orders"]))
    assert len(Scenario.model_validate(payload).events) == len(payload["events"])
    payload["events"].append(event)
    with pytest.raises(ValidationError):
        Scenario.model_validate(payload)


@pytest.mark.parametrize("field", ["time_limit_s", "no_improve_s"])
@pytest.mark.parametrize("value", [601, 86400])
def test_legacy_search_budgets_reject_excessive_values(field, value):
    response = request("POST", "/api/plans", json={"scenario_id": "missing", "params": {field: value}})
    assert response.status_code == 422
    assert any(error["loc"][-1] == field for error in response.json()["detail"])


def test_supported_legacy_search_budget_and_control_metadata_are_accepted():
    from planner.core.models import PlanParams

    assert PlanParams(time_limit_s=600, no_improve_s=600).time_limit_s == 600
    assert PlanParams(time_limit_s=0).time_limit_s == 0


@pytest.mark.parametrize("routes", [
    {"E01": ["A", "B"] * 300 + ["A"]},
    {"E01": ["A"] * 301, "E02": ["B"] * 300},
])
def test_geometry_limits_total_requested_legs_even_with_repeated_pairs(toy, monkeypatch, routes):
    from planner.api import geometry_routes
    from planner.core import geometry

    monkeypatch.setattr(geometry_routes, "_legs_scenario", lambda _: toy)
    monkeypatch.setattr(geometry, "fetch_legs", lambda legs, **kwargs: {leg: None for leg in legs})
    response = request("POST", "/api/geometry/legs", json={"scenario_id": toy.id, "routes": routes})
    assert response.status_code == 422


def test_geometry_accepts_supported_total_leg_count(toy, monkeypatch):
    from planner.api import geometry_routes
    from planner.core import geometry

    monkeypatch.setattr(geometry_routes, "_legs_scenario", lambda _: toy)
    monkeypatch.setattr(geometry, "fetch_legs", lambda legs, **kwargs: {leg: None for leg in legs})
    response = request(
        "POST", "/api/geometry/legs",
        json={"scenario_id": toy.id, "routes": {"E01": ["A", "B"] * 300}},
    )
    assert response.status_code == 200
    assert len(response.json()["legs"]["E01"]) == 600


@pytest.mark.parametrize("endpoint", ["candidates", "nearest"])
@pytest.mark.parametrize("at_time", ["99:99", "24:01", "23:60", "25:00"])
def test_legacy_clock_query_rejects_impossible_times(endpoint, at_time):
    response = request("GET", f"/api/plans/missing/{endpoint}/A", params={"at_time": at_time})
    assert response.status_code == 422
    assert any(error["loc"][-1] == "at_time" for error in response.json()["detail"])


@pytest.mark.parametrize("at_time", ["0:00", "9:05", "23:59", "24:00"])
def test_legacy_clock_query_accepts_supported_times(at_time):
    response = request("GET", "/api/plans/missing/candidates/A", params={"at_time": at_time})
    assert response.status_code == 404


def test_validator_preserves_diagnostics_past_midnight(toy):
    from planner.core.validate import Geo, evaluate_route

    toy.orders[0].duration_min = 1000
    geo = Geo(toy)
    route, violations = evaluate_route(geo, geo.engineers["E03"], ["A"])
    assert route.stops[0].finish == "26:40"
    assert any(violation.code == "SHIFT" for violation in violations)


@pytest.mark.parametrize("model,fields", [
    ("schemas.PlanRequest", {"scenario_id": "demo"}),
    ("schemas.SelectRequest", {}),
    ("schemas.ManualRequest", {"order_id": "A"}),
    ("stage2.CompletionRequest", {}),
    ("stage2.FactorsRequest", {"factors": {}}),
    ("stage2.StartRequest", {"mode": "existing"}),
    ("stage2.RecoveryRequest", {"action": "today"}),
])
def test_all_legacy_request_time_fields_reject_past_midnight(model, fields):
    from pydantic import ValidationError
    from planner.api import schemas, stage2

    module, name = model.split(".")
    with pytest.raises(ValidationError):
        getattr({"schemas": schemas, "stage2": stage2}[module], name)(at_time="25:17", **fields)


@pytest.mark.parametrize("suffix", ["events", "events/jobs"])
def test_event_requests_reject_invalid_event_clock(suffix):
    response = request(
        "POST", f"/api/plans/missing/{suffix}",
        json={"type": "cancel_order", "time": "99:99", "order_id": "A"},
    )
    assert response.status_code == 422


@pytest.mark.parametrize("field", ["window_start", "window_end"])
def test_event_order_requests_reject_invalid_window_clock(toy, field):
    order = toy.orders[0].model_dump(mode="json")
    order[field] = "99:99"
    response = request(
        "POST", "/api/plans/missing/events",
        json={"type": "new_order", "time": "10:00", "order": order},
    )
    assert response.status_code == 422
