"""Стресс-проверка через HTTP на встроенном дне demo: операция, отчёт и словарь плагина."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from planner.api.app import app
from planner.kernel.changes import CommandCall
from planner.plugins.emergency_stress.stress import Settings
from tests.kernel.runtime.test_deployed_demo import MORNING_S, SEARCH, command, finished, query

SESSION = {"X-Session": "emergency-stress-http"}
CALL = {"addresses": 2, "moments": [630, 750], "budget_s": 1}


def test_the_exact_ui_request_passes_the_backend_contract():
    fixture = Path(__file__).resolve().parents[4] / "frontend/tests/fixtures/emergency-stress-request.json"
    body = json.loads(fixture.read_text())
    call = CommandCall.model_validate(body)

    assert call.model_dump(exclude_unset=True) == body
    Settings.model_validate(call.args)


@pytest.fixture(scope="module")
def demo():
    """Встроенный день demo с расчётом ядра и выбранным планом."""
    client = TestClient(app, headers=SESSION)
    upload = client.post("/api/imports/data-beeline.scenario-json", files=[("files", ("demo", b""))])
    imported = finished(client, upload.json())
    day_id = json.loads(imported["result"])["day_id"]
    command(client, "kernel.clock", f"clock-{day_id}", day_id=day_id, args={"at_s": MORNING_S})
    call = {
        "name": "kernel.compute",
        "request_id": f"compute-{day_id}",
        "day_id": day_id,
        "args": {"settings": SEARCH},
    }
    computed = finished(client, client.post("/api/operations/kernel.compute", json=call).json())
    assert computed["state"] == "done", computed["message"]
    plan_id = json.loads(computed["result"])["plan_id"]
    plan = query(client, "kernel.plan", day_id=day_id, plan_id=plan_id).json()["plan"]
    selected = command(
        client,
        "kernel.select",
        f"select-{plan_id}",
        day_id=day_id,
        plan_id=plan_id,
        expected_version=plan["version"],
    )
    assert selected.status_code == 200, selected.text
    return client, day_id, plan


@pytest.mark.slow
def test_the_run_keeps_the_plan_version_and_the_undo_of_the_edit_and_the_report_turns_stale(demo):
    client, day_id, plan = demo
    order_id = next(route[-1] for route in plan["routes"].values() if route)
    edit = {"order_id": order_id}
    moved = command(client, "manual-edit.unassign", "edit", plan_id=plan["id"], expected_version=plan["version"], args=edit)
    assert moved.status_code == 200, moved.text
    edited = query(client, "kernel.plan", day_id=day_id, plan_id=plan["id"]).json()["plan"]
    started = client.post(
        "/api/operations/emergency-stress.run",
        json={
            "name": "emergency-stress.run",
            "day_id": day_id,
            "plan_id": plan["id"],
            "expected_version": edited["version"],
            "request_id": "stress-run",
            "args": CALL,
        },
    )
    done = finished(client, started.json())
    after_run = query(client, "kernel.plan", day_id=day_id, plan_id=plan["id"]).json()["plan"]
    report = query(client, "emergency-stress.report", day_id=day_id, plan_id=plan["id"]).json()
    undone = command(client, "kernel.undo", "undo", plan_id=plan["id"], expected_version=after_run["version"])
    reverted = query(client, "kernel.plan", day_id=day_id, plan_id=plan["id"]).json()["plan"]
    later = query(client, "emergency-stress.report", day_id=day_id, plan_id=plan["id"]).json()

    assert done["state"] == "done", done["message"]
    assert after_run["version"] == edited["version"]
    assert (report["plan_id"], report["version"], report["stale"]) == (plan["id"], edited["version"], False)
    assert len(report["cells"]) == 4
    assert report["worst_at"] == report["cells"][0]["moment"]
    assert report["worst_address"] == report["cells"][0]["order_id"]
    assert undone.status_code == 200, undone.text
    assert reverted["routes"] == plan["routes"]
    assert later["stale"] is True
    words = client.get("/api/i18n/ru").json()["emergency-stress"]
    assert {"title", "worst", "lost", "cell", "stale", "not-served"} <= set(words)
