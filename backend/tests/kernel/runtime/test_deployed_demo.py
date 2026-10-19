import json
import time

import pytest
from fastapi.testclient import TestClient

from planner.api.app import app
from planner.core.models import Priority
from planner.core.validate import Geo
from planner.core.validate import evaluate as core_evaluate
from planner.ingest.store import load

MORNING_S = 8 * 3600
SEARCH = {"kernel": {"time_limit_s": 3, "no_improve_s": 1}}
WAIT_S = 60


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
    assert planned.status_code == 200 and plan["engine"].startswith("engine-ortools@")
    assert plan["tiers"] == ["emergency", "pinned", "coverage", "rating", "engineers", "km"]
    assert card.status_code == 200 and card.json()["explanations"]
    days = (day for folder in tree["folders"] for day in folder["days"])
    assert plan_id in {row["plan"]["id"] for day in days for row in day["plans"]}
    assert selected.status_code == 200, selected.text
    assert today.status_code == 200 and today.json()["clock_s"] == MORNING_S
    assert today.json()["plan"]["id"] == plan_id


def km_like_core(visits):
    """Км маршрута по отрезкам ядра в целых метрах, сложенные и округлённые так, как core/validate."""
    return round(sum(visit["travel_m"] / 1000 for visit in visits), 2)


def kernel_numbers(view):
    metrics = {metric["key"]: metric["value"] for metric in view["metrics"]}
    used = {engineer_id: route["visits"] for engineer_id, route in view["routes"].items() if route["visits"]}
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


def test_the_kernel_validator_counts_the_demo_plan_like_core_validate(demo):
    client, _, _, _, day_id, plan_id = demo

    view = query(client, "kernel.plan", day_id=day_id, plan_id=plan_id).json()
    legs = sum(visit["travel_m"] for route in view["routes"].values() for visit in route["visits"])

    assert kernel_numbers(view) == core_numbers(view["plan"]["routes"])
    assert {metric["key"]: metric["value"] for metric in view["metrics"]}["kernel.distance"] == legs
