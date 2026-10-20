import json
import time

import pytest
from fastapi.testclient import TestClient
from planner.api.app import app

MORNING_S = 8 * 3600
NOON_S = 13 * 3600
SEARCH = {"kernel": {"time_limit_s": 3, "no_improve_s": 1}}
WAIT_S = 60
HOUSE = {"floor": 12, "elevator": False, "wiring": "complex"}
STALE = "duration-variable.stale"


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
    """День demo на пути ядра: расчёт в 08:00, выбранный план, часы дня 13:00."""
    client = TestClient(app, headers={"X-Session": "duration-variable-stale"})
    imported = client.post("/api/imports/data-beeline.scenario-json", files=[("files", ("demo", b""))])
    day_id = json.loads(finished(client, imported.json())["result"])["day_id"]
    command(client, "kernel.clock", f"stale-morning-{day_id}", day_id=day_id, args={"at_s": MORNING_S})
    call = {"name": "kernel.compute", "request_id": f"stale-{day_id}", "day_id": day_id, "args": {"settings": SEARCH}}
    computed = finished(client, client.post("/api/operations/kernel.compute", json=call).json())
    plan_id = json.loads(computed["result"])["plan_id"]
    command(client, "kernel.select", f"stale-select-{plan_id}", day_id=day_id, plan_id=plan_id, expected_version=1)
    command(client, "kernel.clock", f"stale-noon-{day_id}", day_id=day_id, args={"at_s": NOON_S})
    return client, day_id, plan_id


def plan_view(client, day_id, plan_id):
    return query(client, "kernel.plan", day_id=day_id, plan_id=plan_id).json()


def visits(view):
    return {visit["order_id"]: visit for route in view["routes"].values() for visit in route["visits"]}


def span(view, order_id):
    visit = visits(view)[order_id]
    return visit["finish"] - visit["start"]


def stale_notes(view):
    return [note for note in view["plan"]["notes"] if note["key"] == STALE]


def edit(client, day_id, plan_id, order_id, request_id, **factors):
    version = plan_view(client, day_id, plan_id)["plan"]["version"]
    args = {"order_id": order_id, "factors": factors}
    fields = {"day_id": day_id, "plan_id": plan_id, "expected_version": version, "args": args}
    return command(client, "duration-variable.set-factors", request_id, **fields)


def undo(client, day_id, plan_id, request_id):
    version = plan_view(client, day_id, plan_id)["plan"]["version"]
    return command(client, "kernel.undo", request_id, day_id=day_id, plan_id=plan_id, expected_version=version)


class TestStale:
    """Правка характеристик дома помечает план устаревшим заметкой duration-variable.stale."""

    def test_factor_edit_marks_the_plan_for_recalculation(self, demo):
        client, day_id, plan_id = demo
        before = plan_view(client, day_id, plan_id)
        future = [visit for visit in visits(before).values() if visit["depart"] > NOON_S // 60]
        order_id = max(future, key=lambda visit: visit["finish"] - visit["start"])["order_id"]

        first = edit(client, day_id, plan_id, order_id, "stale-1", floor=9, elevator=False)
        second = edit(client, day_id, plan_id, order_id, "stale-2", **HOUSE)
        after = plan_view(client, day_id, plan_id)
        scaled = query(client, "duration-variable.scaled", day_id=day_id, plan_id=plan_id, order_id=order_id).json()

        assert first.status_code == 200, first.text
        assert first.json()["version"] == before["plan"]["version"] + 1
        assert second.status_code == 200, second.text
        assert stale_notes(after) == [{"key": STALE, "params": {"order": order_id}}]
        assert span(after, order_id) == scaled != span(before, order_id)

    def test_saving_the_same_factors_leaves_the_plan_as_computed(self, demo):
        client, day_id, plan_id = demo
        before = plan_view(client, day_id, plan_id)
        marked = {note["params"]["order"] for note in stale_notes(before)}
        future = (visit for visit in visits(before).values() if visit["depart"] > NOON_S // 60)
        order_id = next(visit["order_id"] for visit in future if visit["order_id"] not in marked)
        house = query(client, "duration-variable.factors", day_id=day_id, plan_id=plan_id, order_id=order_id).json()

        saved = edit(client, day_id, plan_id, order_id, "stale-same", **(house["factors"] or {}))

        assert saved.status_code == 200, saved.text
        assert stale_notes(plan_view(client, day_id, plan_id)) == stale_notes(before)

    @pytest.mark.xfail(
        strict=True,
        reason="kernel.undo с plan_id и PlanView.undo берут только правки одного плана (changes.move_target), "
        "без plan_id отмена Put плана даёт kernel.plan.other",
    )
    def test_undo_takes_back_the_factors_and_the_stale_note(self, demo):
        client, day_id, plan_id = demo
        before = plan_view(client, day_id, plan_id)
        marked = {note["params"]["order"] for note in stale_notes(before)}
        future = (visit for visit in visits(before).values() if visit["depart"] > NOON_S // 60)
        order_id = next(visit["order_id"] for visit in future if visit["order_id"] not in marked)
        edited = edit(client, day_id, plan_id, order_id, "stale-undo-edit", floor=3, elevator=True)
        offered = plan_view(client, day_id, plan_id)["undo"]
        undone = undo(client, day_id, plan_id, "stale-undo")
        after = plan_view(client, day_id, plan_id)
        house = query(client, "duration-variable.factors", day_id=day_id, plan_id=plan_id, order_id=order_id).json()

        assert edited.status_code == 200, edited.text
        assert offered is not None and offered["action"] == "duration-variable.set-factors"
        assert undone.status_code == 200, undone.text
        assert stale_notes(after) == stale_notes(before)
        assert house["source"] != "manual"

    def test_factors_of_a_started_order_are_still_refused(self, demo):
        client, day_id, plan_id = demo
        view = plan_view(client, day_id, plan_id)
        order_id = next(visit["order_id"] for visit in visits(view).values() if visit["finish"] < NOON_S // 60)

        refused = edit(client, day_id, plan_id, order_id, "stale-started", **HOUSE)

        assert refused.status_code == 422
        assert "duration-variable.started" in refused.text
