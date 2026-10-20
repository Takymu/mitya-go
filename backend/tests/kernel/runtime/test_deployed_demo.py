import functools
import json
import operator
import os
import shutil
import time

import pytest
from fastapi.testclient import TestClient

from planner.api import kernel
from planner.api.app import app
from planner.core.models import Priority
from planner.core.validate import Geo
from planner.core.validate import evaluate as core_evaluate
from planner.ingest.store import load
from planner.kernel.runtime.day import KERNEL_ACTOR, QUEUE
from planner.kernel.runtime.read.plan import open_plan
from planner.plugins.engine_external.engine import found, solver_command

BINARY = os.environ.get("PLANNER_VRP_BIN", "")
MORNING_S = 8 * 3600
SEARCH = {"kernel": {"time_limit_s": 3, "no_improve_s": 1}}
WAIT_S = 60
ENGINE_PLAN = {
    "E01": ("V-057", "V-058", "V-047", "V-056", "V-001"),
    "E02": ("V-051", "V-050", "V-052", "V-021", "V-035", "V-011", "V-054", "V-036", "V-039"),
    "E03": ("V-046", "V-022", "V-061", "V-065", "V-060", "V-032", "V-006", "V-066"),
    "E04": ("V-025", "V-026", "V-014", "V-002"),
    "E05": ("V-028", "V-027", "V-030", "V-003"),
    "E06": ("V-019", "V-029", "V-024", "V-004"),
    "E07": ("V-037", "V-064", "V-031", "V-041", "V-005", "V-063"),
    "E08": ("V-062", "V-020", "V-013", "V-007"),
    "E09": ("V-023", "V-012", "V-008", "V-059", "V-033"),
    "E10": ("V-034", "V-009", "V-010", "V-038", "V-042", "V-040"),
    "E12": ("V-017", "V-016", "V-015", "V-018", "V-044", "V-043"),
}
HALF_WAY_ROUTE = {"E01": ("V-008", "V-032", "V-001")}


def finished(client, operation):
    deadline = time.monotonic() + WAIT_S
    while operation["state"] == "running" and time.monotonic() < deadline:
        time.sleep(0.05)
        operation = client.get(f"/api/operations/{operation['id']}").json()
    return operation


def command(client, name, request_id, **fields):
    return client.post("/api/commands", json={"name": name, "request_id": request_id, **fields})


def query(client, name, **args):
    return client.post(f"/api/queries/{name}", json=args)


def plan_of(session, settings=SEARCH):
    """Встроенный день demo, часы дня 08:00 и план расчёта ядра с настройками settings."""
    client = TestClient(app, headers={"X-Session": session})
    imported = client.post("/api/imports/data-beeline.scenario-json", files=[("files", ("demo", b""))])
    imported = finished(client, imported.json())
    day_id = json.loads(imported["result"])["day_id"]
    command(client, "kernel.clock", f"clock-{day_id}", day_id=day_id, args={"at_s": MORNING_S})
    call = {"name": "kernel.compute", "request_id": f"compute-{day_id}", "day_id": day_id, "args": {"settings": settings}}
    started = client.post("/api/operations/kernel.compute", json=call)
    computed = finished(client, started.json())
    assert computed["state"] == "done", computed["message"]
    plan_id = json.loads(computed["result"] or "{}").get("plan_id")
    planned = query(client, "kernel.plan", day_id=day_id, plan_id=plan_id)
    assert planned.status_code == 200
    return planned.json()


@pytest.fixture(scope="module")
def demo():
    """Встроенный день demo через импорт data-beeline, часы дня 08:00 и расчёт ядра с коротким поиском."""
    client = TestClient(app, headers={"X-Session": "demo-flow"})
    imported = client.post("/api/imports/data-beeline.scenario-json", files=[("files", ("demo", b""))])
    imported = finished(client, imported.json())
    day_id = json.loads(imported["result"])["day_id"]
    clock = command(client, "kernel.clock", f"clock-{day_id}", day_id=day_id, args={"at_s": MORNING_S})
    call = {"name": "kernel.compute", "request_id": f"compute-{day_id}", "day_id": day_id, "args": {"settings": SEARCH}}
    started = client.post("/api/operations/kernel.compute", json=call)
    computed = finished(client, started.json())
    plan_id = json.loads(computed["result"] or "{}").get("plan_id")
    return client, imported, clock, computed, day_id, plan_id


def test_the_demo_day_goes_from_import_to_the_selected_plan_through_the_kernel_api(demo):
    client, imported, clock, computed, day_id, plan_id = demo

    planned = query(client, "kernel.plan", day_id=day_id, plan_id=plan_id)
    plan = planned.json()["plan"]
    some_order = next(visit["order_id"] for route in planned.json()["routes"].values() for visit in route["visits"])
    card = query(client, "kernel.card", day_id=day_id, plan_id=plan_id, order_id=some_order)
    tree = query(client, "kernel.tree").json()
    selected = command(
        client, "kernel.select", f"select-{plan_id}", day_id=day_id, plan_id=plan_id, expected_version=plan["version"]
    )
    today = query(client, "kernel.day", day_id=day_id)

    assert imported["state"] == "done" and clock.status_code == 200
    assert computed["state"] == "done", computed["message"]
    expected = "engine-external@" if found(solver_command("vrp")) else "engine-ortools@"
    assert planned.status_code == 200 and plan["engine"].startswith(expected)
    assert plan["tiers"] == ["emergency", "pinned", "coverage", "rating", "engineers", "km"]
    assert card.status_code == 200 and card.json()["explanations"]
    days = (day for folder in tree["folders"] for day in folder["days"])
    assert plan_id in {row["plan"]["id"] for day in days for row in day["plans"]}
    assert selected.status_code == 200, selected.text
    assert today.status_code == 200 and today.json()["clock_s"] == MORNING_S
    assert today.json()["plan"]["id"] == plan_id


@pytest.mark.skipif(found(solver_command("vrp")), reason="на PATH есть решатель vrp или задан PLANNER_VRP_BIN")
def test_the_default_deployer_falls_back_to_ortools_when_the_solver_is_missing():
    body = plan_of("default-fallback")

    plan = body["plan"]
    fallback = {"key": "kernel.engine.unavailable", "params": {"engine": "engine-external", "next": "engine-ortools"}}

    assert plan["engine"].startswith("engine-ortools@")
    assert fallback in plan["notes"]
    assert body["unassigned"] == [] and body["violations"] == []


def test_a_plan_layer_engine_ortools_runs_ortools_without_the_fallback_note():
    settings = {"kernel": {"engine": "engine-ortools", "time_limit_s": 3, "no_improve_s": 1}}
    body = plan_of("plan-ortools", settings)

    plan = body["plan"]

    assert plan["engine"].startswith("engine-ortools@")
    switches = ("kernel.engine.fallback", "kernel.engine.unavailable")
    assert [note for note in plan["notes"] if note["key"] in switches] == []
    assert body["unassigned"] == [] and body["violations"] == []


@pytest.mark.slow
@pytest.mark.skipif(not os.path.isfile(BINARY), reason="решатель vrp не собран: путь к нему в PLANNER_VRP_BIN")
def test_the_default_deployer_runs_the_real_external_engine():
    body = plan_of("real-engine")

    assert body["plan"]["engine"].startswith("engine-external@")
    assert body["unassigned"] == [] and body["violations"] == []


def km_like_core(visits):
    """Км маршрута как в core/validate: отрезки по одному прибавляются к 0.0, не точным sum Python 3.12, и сотые."""
    return round(functools.reduce(operator.add, (visit.travel_m / 1000 for visit in visits), 0.0), 2)


def kernel_numbers(evaluation):
    metrics = {metric.key: metric.value for metric in evaluation.metrics}
    used = {engineer_id: route.visits for engineer_id, route in evaluation.routes.items() if route.visits}
    routes = {engineer_id: km_like_core(visits) for engineer_id, visits in used.items()}
    keys = ("kernel.placed", "coverage-tiers.emergency", "kernel.engineers")
    return (*(int(metrics[key]) for key in keys), routes)


def core_numbers(routes):
    scenario = load("demo")
    assignment = {engineer_id: list(ids) for engineer_id, ids in routes.items()}
    evaluated, _ = core_evaluate(Geo(scenario), assignment, lunch=True)
    used = [route for route in evaluated if route.stops]
    placed = {stop.order_id for route in used for stop in route.stops}
    urgent = {order.id for order in scenario.orders if order.priority is Priority.URGENT}
    return len(placed), len(placed & urgent), len(used), {route.engineer_id: route.distance_km for route in used}


@pytest.mark.parametrize("routes", [ENGINE_PLAN, HALF_WAY_ROUTE], ids=["engine-plan", "half-way-km"])
def test_the_kernel_validator_counts_the_demo_plan_like_core_validate(demo, routes, tmp_path, monkeypatch):
    _, _, _, _, day_id, plan_id = demo

    copied = tmp_path / "kernel"
    with QUEUE:
        shutil.copytree(kernel.KERNEL_DIR, copied)
    monkeypatch.setattr(kernel, "KERNEL_DIR", copied)
    built = kernel.runtime()
    try:
        evaluation = open_plan(built, KERNEL_ACTOR, day_id, plan_id).evaluate(routes)
    finally:
        built.store.close()
    legs = sum(visit.travel_m for route in evaluation.routes.values() for visit in route.visits)

    assert kernel_numbers(evaluation) == core_numbers(routes)
    assert {metric.key: metric.value for metric in evaluation.metrics}["kernel.distance"] == legs


def test_the_default_plan_of_the_demo_day_keeps_every_soft_bound(demo):
    client, _, _, _, day_id, plan_id = demo

    plan = query(client, "kernel.plan", day_id=day_id, plan_id=plan_id).json()["plan"]

    assert [note for note in plan["notes"] if note["key"] == "kernel.soft.dropped"] == []


def test_the_field_query_returns_the_posted_marks_and_status_of_the_demo_day():
    planned = plan_of("field-flow")
    client = TestClient(app, headers={"X-Session": "field-flow"})
    plan = planned["plan"]
    day_id, plan_id = plan["day_id"], plan["id"]
    selected = command(
        client, "kernel.select", f"select-{plan_id}", day_id=day_id, plan_id=plan_id, expected_version=plan["version"]
    )
    assert selected.status_code == 200, selected.text
    engineer_id, route = next((engineer, route) for engineer, route in plan["routes"].items() if route)
    order_id = route[0]
    events = [
        {"type": "position", "engineer_id": engineer_id, "at_s": 9 * 3600, "lat": 55.75, "lon": 37.6},
        {"type": "position", "engineer_id": engineer_id, "at_s": 9 * 3600 + 60, "lat": 55.76, "lon": 37.61},
        {"type": "status", "engineer_id": engineer_id, "order_id": order_id, "status": "departed", "at_s": 9 * 3600 + 30},
    ]
    posted = command(client, "field-http.push", f"push-{day_id}", day_id=day_id, args={"events": events})
    clock = command(client, "kernel.clock", f"field-clock-{day_id}", day_id=day_id, args={"at_s": 9 * 3600 + 60})
    assert clock.status_code == 200, clock.text

    found = query(client, "kernel.field", day_id=day_id)
    filtered = query(client, "kernel.field", day_id=day_id, since_s=9 * 3600).json()

    assert posted.status_code == 200, posted.text
    assert found.status_code == 200, found.text
    marks = found.json()["engineers"][engineer_id]
    assert [mark["t_s"] for mark in marks["marks"]] == [9 * 3600, 9 * 3600 + 60]
    assert marks["status"] == {"status": "departed", "order_id": order_id, "t_s": 9 * 3600 + 30}
    assert marks["last_mark_s"] == 9 * 3600 + 60
    assert [mark["t_s"] for mark in filtered["engineers"][engineer_id]["marks"]] == [9 * 3600 + 60]
