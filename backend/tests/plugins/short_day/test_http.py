import json

import pytest
from fastapi.testclient import TestClient

from planner.api.app import app
from tests.kernel.runtime.test_deployed_demo import MORNING_S, command, finished, query


@pytest.mark.slow
def test_demo_plan_accepts_short_day_settings_and_exposes_the_schema_and_translations():
    client = TestClient(app, headers={"X-Session": "short-day-http"})
    defaults = query(client, "kernel.settings").json()["params"]
    plugins = client.get("/api/plugins").json()
    plugin = next(item for item in plugins if item["manifest"]["id"] == "short-day")
    schema = plugin["manifest"]["settings"]["properties"]

    assert plugin["enabled"] is True
    assert defaults["settings"]["short-day"] == {"enabled": False, "after_min": 1020, "per_min": 1000, "engineers": []}
    assert (schema["after_min"]["minimum"], schema["after_min"]["maximum"]) == (0, 1440)
    assert schema["per_min"]["minimum"] == 0
    for lang in ("ru", "en"):
        words = client.get(f"/api/i18n/{lang}").json()["short-day"]
        assert {"title", "description", "explain.late-end", *(f"setting.{key}" for key in schema)} <= words.keys()

    uploaded = client.post("/api/imports/data-beeline.scenario-json", files=[("files", ("demo", b""))])
    imported = finished(client, uploaded.json())
    assert imported["state"] == "done", imported
    day_id = json.loads(imported["result"])["day_id"]
    clock = command(client, "kernel.clock", f"clock-{day_id}", day_id=day_id, args={"at_s": MORNING_S})
    assert clock.status_code == 200, clock.text
    settings = {"enabled": True, "after_min": 540, "per_min": 1000, "engineers": []}
    requested = {
        "name": "kernel.compute",
        "request_id": f"short-day-{day_id}",
        "day_id": day_id,
        "args": {"settings": {"kernel": {"engine": "engine-ortools", "time_limit_s": 1, "no_improve_s": 1}, "short-day": settings}},
    }
    computed = finished(client, client.post("/api/operations/kernel.compute", json=requested).json())
    assert computed["state"] == "done", computed
    plan_id = json.loads(computed["result"])["plan_id"]
    planned = query(client, "kernel.plan", day_id=day_id, plan_id=plan_id).json()

    assert planned["plan"]["params"]["settings"]["short-day"] == settings
    assert planned["violations"] == []
    assert [note for note in planned["plan"]["notes"] if note["key"] == "kernel.engine.dropped" and note["params"].get("plugin") == "short-day"] == []
    engineer_id, route = next((engineer_id, route) for engineer_id, route in planned["routes"].items() if route["visits"])
    assert route["visits"] and route["end"] > settings["after_min"]
    card = query(client, "kernel.card", day_id=day_id, plan_id=plan_id, engineer_id=engineer_id).json()
    lines = [line for line in card["explanations"] if line["message"]["key"] == "short-day.explain.late-end"]
    assert len(lines) == 1
    assert lines[0]["message"]["params"] == {
        "end": f"{route['end'] // 60:02d}:{route['end'] % 60:02d}",
        "limit": "09:00",
        "minutes": route["end"] - 540,
    }
