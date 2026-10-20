import sys
import threading
import time
from dataclasses import dataclass, replace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from planner.kernel import KERNEL
from planner.kernel.changes import UNDO, Actor, Block, CommandCall, Delete, Put, Reply
from planner.kernel.manifest import Manifest, PluginStatus
from planner.kernel.messages import message
from planner.kernel.records import Day, Point, PositionFact
from planner.kernel.runtime import commands, http
from planner.kernel.runtime.commands import Rejected, execute, intake
from tests.kernel.runtime import test_end_to_end as end_to_end
from tests.kernel.runtime.test_end_to_end import PLUGINS, module
from tests.kernel.runtime.world import DAY, DISPATCHER

runtime = end_to_end.runtime


@dataclass(frozen=True)
class Link:
    id: str
    token_hash: str


def link_call(request_id="i1"):
    return CommandCall(name="edit.issue", day_id=DAY.id, request_id=request_id, args={"engineer_id": "e1"})


@pytest.mark.parametrize("changes", [(Put(Link("e1", "hash")),), ()])
def test_a_secret_result_reaches_the_client_once_and_stays_out_of_the_replay_cache(world, changes):
    world.command("edit.issue", lambda args, view: Reply(changes, {"link": "https://x/#token=t0p"}, secret=True))

    first = execute(world.runtime, link_call(), DISPATCHER)
    again = execute(world.runtime, link_call(), DISPATCHER)

    assert first.result == {"link": "https://x/#token=t0p"}
    assert again == first.model_copy(update={"result": {}})
    assert all("t0p" not in str(kept.result) for kept in world.store.replies.values())


def test_a_secret_operation_result_reaches_the_client_once(world):
    issue = Reply((Put(Link("e1", "hash")),), {"link": "https://x/#token=t0p"}, secret=True)
    world.add("operations", "edit.issue", lambda args, view: issue)
    operations = commands.operations(world.runtime)
    started = operations.start(link_call(), DISPATCHER)
    deadline = time.monotonic() + 5
    state = started
    while state.state == "running" and time.monotonic() < deadline:
        time.sleep(0.005)
        state = operations.get(started.id)

    again = operations.get(started.id)
    retried = operations.start(link_call(), DISPATCHER)

    assert state.state == "done" and "t0p" in state.result
    assert retried.id == again.id == started.id
    assert "t0p" not in again.result and "t0p" not in retried.result


def irreversible(world, *keys):
    manifest = Manifest(id="edit", version="1.0.0", contract="1.0", irreversible=keys)
    statuses = {"edit": PluginStatus(manifest=manifest, enabled=True)}
    return replace(world.runtime, registry=lambda plugins: replace(world.registry(plugins), statuses=statuses))


def undo(request_id="u1"):
    return CommandCall(name=UNDO, day_id=DAY.id, request_id=request_id)


def test_undo_stops_at_a_command_its_plugin_declares_irreversible(world):
    world.command("edit.issue", lambda args, view: [Put(Link("e1", "hash"))])
    world.command("edit.revoke", lambda args, view: [Delete(Link, "e1")])
    runtime = irreversible(world, "revoke")
    execute(runtime, link_call(), DISPATCHER)
    execute(runtime, CommandCall(name="edit.revoke", day_id=DAY.id, request_id="v1"), DISPATCHER)

    refused = execute(runtime, undo(), DISPATCHER)

    assert refused == Rejected(reasons=(message(KERNEL, "undo.final"),))
    assert world.store.records(DAY.id).get(Link, "e1") is None


def test_undo_still_reverts_a_command_that_is_not_declared_irreversible(world):
    world.command("edit.issue", lambda args, view: [Put(Link("e1", "hash"))])
    runtime = irreversible(world, "revoke")
    execute(runtime, link_call(), DISPATCHER)

    execute(runtime, undo(), DISPATCHER)

    assert world.store.records(DAY.id).get(Link, "e1") is None


def test_undo_does_not_move_the_simulation_clock_back(world):
    clock = CommandCall(name="kernel.clock", day_id=DAY.id, request_id="k1", args={"at_s": 45000})
    execute(world.runtime, clock, DISPATCHER)

    refused = execute(world.runtime, undo(), DISPATCHER)

    assert refused == Rejected(reasons=(message(KERNEL, "undo.final"),))
    assert world.store.records(DAY.id).get(Day, DAY.id).fields == {"clock_s": 45000}


def test_a_third_compute_is_refused_while_two_run(runtime, monkeypatch):
    hold = threading.Event()
    holding = module("toy-hold", lambda api: api.add("strategy", lambda attempt, view: hold.wait(5) and attempt()))
    monkeypatch.setitem(sys.modules, holding.__name__, holding)
    app = FastAPI()
    app.include_router(http.router(runtime, commands.operations(runtime)))
    client = TestClient(app, headers={"X-Session": "s1"})

    def start(request_id):
        body = {"name": "kernel.compute", "day_id": DAY.id, "request_id": request_id}
        return client.post("/api/operations/kernel.compute", json=body | {"args": {"plugins": [*PLUGINS, "toy-hold"]}})

    running = [start("c1").json(), start("c2").json()]
    refused = start("c3")
    hold.set()
    ended = [finished(client, operation["id"]) for operation in running]
    later = finished(client, start("c4").json()["id"])

    assert refused.status_code == 422
    assert refused.json()["detail"]["reasons"] == [{"key": "kernel.compute.busy", "params": {"limit": 2}}]
    assert [state["state"] for state in (*ended, later)] == ["done", "done", "done"]


def finished(client, operation_id):
    deadline = time.monotonic() + 5
    state = client.get(f"/api/operations/{operation_id}").json()
    while state["state"] == "running" and time.monotonic() < deadline:
        time.sleep(0.005)
        state = client.get(f"/api/operations/{operation_id}").json()
    return state


PHONE = Actor("device", "phone", "e1")


def own_engineer(moment, view):
    engineers = {fact["engineer_id"] for fact in moment.command.args.get("changes", ())}
    return None if engineers <= {view.actor.subject} else Block(message("link", "token.other-engineer"))


@pytest.mark.parametrize("engineer", ["e1", "e2"])
def test_a_device_guard_sees_the_intake_facts_before_they_are_written(world, engineer):
    fact = PositionFact(engineer, 30000, Point(55.7, 37.6))
    world.add("intake", "field.tracker", lambda body, headers, view: [Put(fact)])
    world.hook("before:command", "link", own_engineer)

    answer = intake(world.runtime, "field.tracker", b"{}", {}, PHONE)

    written = world.store.records(DAY.id).get(PositionFact, fact.id)
    if engineer == "e1":
        assert written == fact and answer.seq == 1
    else:
        assert answer == Rejected(reasons=(message("link", "token.other-engineer"),)) and written is None
