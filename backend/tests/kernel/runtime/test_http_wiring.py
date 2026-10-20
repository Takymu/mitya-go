import json
import sys
import time
import types
from dataclasses import replace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from planner.kernel import KERNEL
from planner.kernel.manifest import Manifest, PluginStatus
from planner.kernel.messages import message
from planner.kernel.runtime import commands, http, loader, read
from planner.kernel.runtime.commands import Rejected, operations
from planner.kernel.runtime.read import ReadQuery
from planner.kernel.settings import VariantParams
from planner.kernel.views import PlanArgs, SettingsView

ANSWER = SettingsView(params=VariantParams(plugins=("edit",)), required=(), kernel_schema={})


def serve(runtime):
    app = FastAPI()
    app.include_router(http.router(runtime, operations(runtime)))
    return TestClient(app)


@pytest.fixture
def client(world):
    return serve(world.runtime)


@pytest.fixture
def answers(monkeypatch):
    asked = []

    def handler(runtime, actor, args):
        asked.append(args)
        return ANSWER

    monkeypatch.setattr(read, "QUERIES", {**read.QUERIES, "kernel.plan": ReadQuery(PlanArgs, SettingsView, handler)})
    return asked


def test_a_kernel_query_is_answered_by_its_read_handler(client, answers):
    response = client.post("/api/queries/kernel.plan", json={"day_id": "d1"})

    assert response.status_code == 200
    assert response.json() == ANSWER.model_dump(mode="json")
    assert answers == [PlanArgs(day_id="d1")]


def test_query_args_off_the_schema_are_422_with_the_fields(client, answers):
    response = client.post("/api/queries/kernel.plan", json={"day_id": "", "extra": 1})

    assert response.status_code == 422
    assert response.json()["detail"] == {"key": "kernel.request.invalid", "params": {"fields": ["day_id", "extra"]}}
    assert answers == []


def test_a_command_or_query_body_off_the_schema_is_422_with_the_fields(client):
    command = client.post("/api/commands", json={"name": "edit.move", "at": 1440})
    query = client.post("/api/queries/kernel.plan", content=b"[1]")

    assert command.status_code == query.status_code == 422
    assert command.json()["detail"] == {"key": "kernel.request.invalid", "params": {"fields": ["at", "request_id"]}}
    assert query.json()["detail"] == {"key": "kernel.request.invalid", "params": {"fields": []}}


@pytest.mark.parametrize(
    "reason", [message(KERNEL, "plan.missing", plan="p9"), message(KERNEL, "day.missing", day="d9")]
)
def test_a_missing_day_or_plan_of_a_kernel_query_is_404_with_the_kernel_reason(client, monkeypatch, reason):
    missing = ReadQuery(PlanArgs, SettingsView, lambda runtime, actor, args: Rejected(reasons=(reason,)))
    monkeypatch.setattr(read, "QUERIES", {**read.QUERIES, "kernel.plan": missing})

    response = client.post("/api/queries/kernel.plan", json={"day_id": "d9"})

    assert response.status_code == 404
    assert response.json()["detail"] == reason.model_dump(mode="json")


def test_a_disk_failure_under_a_command_is_503_with_a_kernel_reason(client, monkeypatch):
    def full_disk(*args):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(commands, "execute", full_disk)

    response = client.post("/api/commands", json={"name": "edit.move", "day_id": "d1", "request_id": "r1"})

    assert response.status_code == 503
    assert response.json()["detail"] == {"key": "kernel.store.failed", "params": {}}


def installed(monkeypatch, folder, plugin_id, texts):
    plugin = types.ModuleType(f"planner.plugins.{plugin_id}")
    plugin.MANIFEST = Manifest(id=plugin_id, version="1.0.0", contract="1.0", i18n=plugin_id)
    plugin.register = lambda api: None
    plugin.__file__ = str(folder / plugin_id / "__init__.py")
    (folder / plugin_id / "i18n").mkdir(parents=True)
    (folder / plugin_id / "i18n" / "en.json").write_text(json.dumps(texts), encoding="utf-8")
    monkeypatch.setitem(sys.modules, plugin.__name__, plugin)
    return plugin.MANIFEST


def test_dictionaries_name_disabled_plugins_by_title_and_description(world, monkeypatch, tmp_path):
    texts = {"title": "Roads", "description": "Road travel time", "unit": "km"}
    rails = installed(monkeypatch, tmp_path, "rails", texts | {"title": "Rails"})
    statuses = {
        "roads": PluginStatus(manifest=installed(monkeypatch, tmp_path, "roads", texts), enabled=True),
        "rails": PluginStatus(manifest=rails, enabled=False),
    }
    monkeypatch.setattr(http, "dictionaries", loader.dictionaries)
    runtime = replace(world.runtime, registry=lambda plugins: replace(world.registry(plugins), statuses=statuses))

    words = serve(runtime).get("/api/i18n/en").json()

    assert words["roads"] == texts
    assert words["rails"] == {"title": "Rails", "description": "Road travel time"}
    assert words["kernel"]["request.invalid"].startswith("The request")


def test_a_disabled_plugin_with_a_broken_dictionary_leaves_the_other_dictionaries(world, monkeypatch, tmp_path):
    texts = {"title": "Roads", "description": "Road travel time"}
    rails = installed(monkeypatch, tmp_path, "rails", texts)
    (tmp_path / "rails" / "i18n" / "en.json").write_text("{not json", encoding="utf-8")
    broken = (message(KERNEL, "plugin.i18n", plugin="rails"),)
    statuses = {
        "roads": PluginStatus(manifest=installed(monkeypatch, tmp_path, "roads", texts), enabled=True),
        "rails": PluginStatus(manifest=rails, enabled=False, reasons=broken),
    }
    monkeypatch.setattr(http, "dictionaries", loader.dictionaries)
    runtime = replace(world.runtime, registry=lambda plugins: replace(world.registry(plugins), statuses=statuses))

    response = serve(runtime).get("/api/i18n/en")

    assert response.status_code == 200
    assert response.json()["roads"] == texts and "kernel" in response.json() and "rails" not in response.json()


def finished(client, operation_id):
    deadline = time.monotonic() + 5
    state = client.get(f"/api/operations/{operation_id}").json()
    while state["state"] == "running" and time.monotonic() < deadline:
        time.sleep(0.005)
        state = client.get(f"/api/operations/{operation_id}").json()
    return state


def test_an_operation_started_again_with_the_same_request_id_is_the_same_operation(world, client):
    runs = []
    world.add("operations", "whatif.scan", lambda args, view: runs.append(args) or [])
    body = {"name": "whatif.scan", "day_id": "d1", "request_id": "o1"}

    first = client.post("/api/operations/whatif.scan", json=body).json()
    finished(client, first["id"])
    again = client.post("/api/operations/whatif.scan", json=body).json()

    assert again["id"] == first["id"] and again["state"] == "done" and runs == [{}]


@pytest.mark.parametrize(
    ("name", "args"), [("whatif.scan", {"a": 2}), ("whatif.other", {}), ("kernel.compute", {})]
)
def test_a_request_id_reused_for_another_operation_is_422_and_starts_nothing(world, client, name, args):
    runs = []
    world.add("operations", "whatif.scan", lambda args, view: runs.append(args) or [])
    first = client.post("/api/operations/whatif.scan", json={"name": "x", "day_id": "d1", "request_id": "o1"}).json()
    finished(client, first["id"])

    again = client.post(f"/api/operations/{name}", json={"name": name, "day_id": "d1", "request_id": "o1", "args": args})

    assert again.status_code == 422
    assert again.json()["detail"]["reasons"][0]["key"] == "kernel.request.reused"
    assert runs == [{}]
