import json
import threading
import time
from dataclasses import replace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from planner.kernel.changes import Actor, Block, Put
from planner.kernel.editor import Operation
from planner.kernel.messages import message
from planner.kernel.records import Point, PositionFact
from planner.kernel.runtime import http
from planner.kernel.runtime.commands import MAX_BODY_BYTES, operations
from tests.kernel.runtime.world import PLAN


def serve(world, runner):
    app = FastAPI()
    app.include_router(http.router(world.runtime, runner))
    return TestClient(app)


@pytest.fixture
def client(world):
    return serve(world, operations(world.runtime))


def command(**fields):
    return {"name": "edit.move", "plan_id": PLAN.id, "expected_version": 1, "request_id": "r1"} | fields


def swap(args, view):
    return [Put(replace(view.plan, routes={"e1": ("o2", "o1")}))]


def test_command_is_committed(world, client):
    world.command("edit.move", swap)

    response = client.post("/api/commands", json=command())

    assert response.status_code == 200
    assert response.json() == {"seq": 1, "day_id": "d1", "plan_id": "p1", "version": 2, "result": {}}


def test_stale_command_is_409_with_the_reason(world, client):
    world.command("edit.move", swap)

    response = client.post("/api/commands", json=command(expected_version=7))

    assert response.status_code == 409
    assert response.json()["detail"]["reason"] == {
        "key": "kernel.conflict",
        "params": {"plan": "p1", "expected": 7, "actual": 1},
    }


def test_rejected_command_is_422_with_the_reason(world, client):
    world.command("edit.move", lambda args, view: Block(message("edit", "pinned")))

    response = client.post("/api/commands", json=command())

    assert response.status_code == 422
    assert response.json()["detail"]["reasons"] == [{"key": "edit.pinned", "params": {}}]


def test_large_body_is_refused_before_parsing(world, client):
    world.command("edit.move", swap)

    response = client.post("/api/commands", content=b"x" * (MAX_BODY_BYTES + 1))

    assert response.status_code == 413
    assert response.json()["detail"] == {"key": "kernel.body.too-large", "params": {"max_mb": 1}}
    assert world.store.journal("d1") == ()


def test_command_without_a_plan_version_is_a_schema_error(client):
    response = client.post("/api/commands", content=json.dumps(command(expected_version=None)))

    assert response.status_code == 422


def test_query_answers_with_the_handler_json(world, client):
    world.add("queries", "edit.candidates", lambda args, view: {"plan": view.plan.id, "asked": args["order"]})

    response = client.post("/api/queries/edit.candidates", json={"plan_id": "p1", "order": "o1"})

    assert response.json() == {"plan": "p1", "asked": "o1"}


def test_unknown_token_is_401_and_a_known_one_acts(world, client):
    seen = []
    world.add("actor", "devices.token", lambda token, view: Actor("device", "phone") if token == "t1" else None)
    world.command("edit.move", lambda args, view: seen.append(view.actor) or [])

    refused = client.post("/api/commands", json=command(), headers={"Authorization": "Bearer t2"})
    client.post("/api/commands", json=command(), headers={"Authorization": "Bearer t1"})

    assert refused.status_code == 401 and seen == [Actor("device", "phone")]


def test_streamed_large_body_is_refused_too(client):
    response = client.post("/api/intake/field.tracker", content=iter([b"x" * MAX_BODY_BYTES, b"x"]))

    assert response.status_code == 413


def test_intake_takes_the_raw_body_of_a_device(world, client):
    seen = []
    world.add("actor", "devices.token", lambda token, view: Actor("device", "phone", "e1") if token == "t1" else None)
    world.add("intake", "field.tracker", lambda body, headers, view: seen.append((body, headers["x-engineer"])) or [])

    response = client.post(
        "/api/intake/field.tracker", content=b"raw", headers={"X-Engineer": "e1", "Authorization": "Bearer t1"}
    )

    assert response.status_code == 200 and seen == [(b"raw", "e1")]


def test_intake_without_a_device_is_401_and_reaches_no_handler(world, client):
    seen = []
    world.add("intake", "field.tracker", lambda body, headers, view: seen.append(body) or [])

    response = client.post("/api/intake/field.tracker", content=b"raw", headers={"X-Session": "s1"})

    assert response.status_code == 401 and response.json()["detail"] == {"key": "kernel.actor.unknown", "params": {}}
    assert seen == []


def test_plugins_and_dictionaries_of_the_deployer_set(world, client):
    world.dictionaries["en"] = {"kernel": {"conflict": "Changed"}}

    plugins = client.get("/api/plugins").json()
    words = client.get("/api/i18n/en", params={"plan_id": "p1"}).json()

    assert [status["manifest"]["id"] for status in plugins] == ["edit"] and plugins[0]["enabled"]
    assert words == {"kernel": {"conflict": "Changed"}}


def test_operation_runs_and_notifies_through_the_api(world, client):
    world.add("operations", "whatif.scan", lambda args, view: [])

    started = client.post(
        "/api/operations/whatif.scan", json={"name": "whatif.scan", "day_id": "d1", "request_id": "o"}
    )
    deadline = time.monotonic() + 2
    while (
        client.get(f"/api/operations/{started.json()['id']}").json()["state"] == "running"
        and time.monotonic() < deadline
    ):
        time.sleep(0.005)

    assert client.get(f"/api/operations/{started.json()['id']}").json()["state"] == "done"
    assert [note["message"]["key"] for note in client.get("/api/notifications").json()] == ["kernel.operation.done"]
    assert client.post(f"/api/operations/{started.json()['id']}/cancel").status_code == 200
    assert client.get("/api/operations/missing").status_code == 404
    assert client.post("/api/operations/missing/cancel").status_code == 404


class Imports:
    def __init__(self):
        self.calls = []
        self.threads = []

    def start_import(self, key, files, actor, day_id):
        self.calls.append((key, files, day_id))
        self.threads.append(threading.current_thread())
        return Operation(id="i1", kind=key, actor=actor)


def test_import_takes_files_by_name_and_refuses_bad_names(world):
    imports = Imports()
    client = serve(world, imports)

    good = client.post("/api/imports/data.beeline", files=[("files", ("orders.xlsx", b"x"))], params={"day_id": "d1"})
    bad = client.post("/api/imports/data.beeline", files=[("files", (".hidden", b"x"))])

    assert good.json()["id"] == "i1" and imports.calls == [("data.beeline", {"orders.xlsx": b"x"}, "d1")]
    assert bad.status_code == 422 and bad.json()["detail"] == {
        "key": "kernel.upload.name",
        "params": {"name": ".hidden"},
    }


def test_import_refuses_a_file_over_the_upload_limit(world, monkeypatch):
    monkeypatch.setattr(http, "MAX_UPLOAD_BYTES", 4)
    imports = Imports()
    client = serve(world, imports)

    fits = client.post("/api/imports/data.beeline", files=[("files", ("orders.xlsx", b"xxxx"))])
    large = client.post("/api/imports/data.beeline", files=[("files", ("orders.xlsx", b"xxxxx"))])

    assert fits.status_code == 200 and large.status_code == 413
    assert large.json()["detail"]["key"] == "kernel.body.too-large" and len(imports.calls) == 1


def test_operation_commits_with_the_plan_and_version_of_the_request(world, client):
    world.add("operations", "whatif.scan", swap)

    started = client.post("/api/operations/whatif.scan", json=command(name="whatif.scan", expected_version=99))
    state = f"/api/operations/{started.json()['id']}"
    deadline = time.monotonic() + 2
    while client.get(state).json()["state"] == "running" and time.monotonic() < deadline:
        time.sleep(0.005)

    assert client.get(state).json()["state"] == "failed"
    assert world.plan() == PLAN


def test_import_refuses_a_request_over_the_total_limit_and_repeated_names(world, monkeypatch):
    monkeypatch.setattr(http, "MAX_UPLOAD_TOTAL", 300)
    imports = Imports()
    client = serve(world, imports)

    large = client.post("/api/imports/data.beeline", files=[("files", ("orders.xlsx", b"x" * 400))])
    twice = client.post("/api/imports/data.beeline", files=[("files", ("a.csv", b"1")), ("files", ("a.csv", b"2"))])

    assert large.status_code == 413 and twice.status_code == 422 and imports.calls == []
    assert twice.json()["detail"] == {"key": "kernel.upload.name", "params": {"name": "a.csv"}}


def test_import_runs_off_the_event_loop(world):
    imports = Imports()

    serve(world, imports).post("/api/imports/data.beeline", files=[("files", ("orders.xlsx", b"x"))])

    assert imports.threads[0].name.startswith("AnyIO worker")


def test_a_reason_with_a_non_finite_number_is_still_json(world, client):
    world.command("edit.ping", lambda args, view: [Put(PositionFact("e1", 100, Point(float("nan"), float("-inf"))))])

    response = client.post("/api/commands", json={"name": "edit.ping", "day_id": "d1", "request_id": "n1"})

    assert response.status_code == 422
    assert [reason["params"]["value"] for reason in response.json()["detail"]["reasons"]] == ["nan", "-inf"]
