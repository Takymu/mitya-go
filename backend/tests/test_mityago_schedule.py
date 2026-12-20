"""The shift timeline, transfer preview and confirmed route must share the same schedule."""
from copy import deepcopy

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from planner.dispatch import api
from planner.dispatch.models import minute
from planner.dispatch.service import Store, command, demo, view


@pytest.fixture
def desk(tmp_path, monkeypatch):
    store = Store(tmp_path / "test.sqlite3")
    monkeypatch.setattr(api, "store", store)
    app = FastAPI()
    app.include_router(api.router)
    with TestClient(app) as client:
        yield client, store


URL = "/api/dispatch"


def move(revision, worker="m6", key="1046"):
    return dict(action="assign", worker=worker, key=key, revision=revision, reason="Ключи у Павла")


def check_calendar(data):
    jobs = {j["id"]: j for j in data["jobs"]}
    for worker in data["workers"]:
        key = worker["id"]
        row = data["schedule"][key]
        visits = row["slots"]
        assert row["closed"] + [v["job"] for v in visits] == data["routes"].get(key, [])
        assert row["travel"] == sum(leg["minutes"] for leg in data["geometry"][key])
        if worker["absent"]:
            assert not row["free"]
            continue
        cursor = max(minute(worker["start"]), data["now"])
        for begin, end in sorted([*row["free"], *[[v["depart"], v["finish"]] for v in visits]]):
            assert begin == cursor < end
            cursor = end
        assert cursor == minute(worker["end"])
        for v in visits:
            j = jobs[v["job"]]
            assert v["start"] - v["depart"] == j["minutes"]
            assert minute(j["start"]) <= v["start"] < v["finish"] <= minute(j["end"])
            assert v["finish"] - v["start"] == j["duration"]


@pytest.mark.parametrize("confirmed", [False, True])
def test_move_changes_both_schedules_and_undo_restores_them(desk, confirmed):
    c, store = desk
    if confirmed:
        c.post(URL, json=dict(action="confirm", revision=0)).raise_for_status()
    before = c.get(URL).json()
    previous_ticket = store.apply().jobs["1046"].ticket
    rev = before["revision"]
    check_calendar(before)
    assert before["schedule"]["m6"]["slots"][0]["start"] == minute("11:00")
    preview = c.get(URL + "/preview", params={"revision": rev, "job": "1046", "worker": "m6"}).json()
    assert c.get(URL).json() == before
    for worker in ("m1", "m6"):
        assert preview["schedule"][worker] != before["schedule"][worker]
        assert preview["geometry"][worker] != before["geometry"][worker]
    assert preview["schedule"]["m6"]["slots"][1]["start"] == minute("11:22")
    assert preview["schedule"]["m6"]["free"] == [[540, 614], [717, 1080]]
    assert preview["schedule"]["m1"]["free"] == [[590, 890], [960, 1080]]
    saved = c.post(URL, json=move(rev)).json()
    check_calendar(saved)
    assert saved["schedule"] == preview["schedule"] and saved["geometry"] == preview["geometry"]
    assert store.apply().jobs["1046"].ticket != previous_ticket
    assert saved["undo"] == "1046" and saved["log"][0]["reason"] == "Ключи у Павла"
    assert c.post(URL, json=move(rev, "m2")).status_code == 409
    assert c.get(URL).json()["schedule"] == saved["schedule"]
    restored = c.post(URL, json=dict(action="undo", revision=rev + 1)).json()
    assert not restored["undo"]
    for field in ("routes", "geometry", "schedule", "report"):
        assert restored[field] == before[field]
    job = store.apply().jobs["1046"]
    if confirmed:
        assert job.owner == "m1" and job.ticket and job.ticket != previous_ticket
    else:
        assert not job.owner and not job.ticket and job.status == "open"


def test_rejections_do_not_change_shift(desk):
    c, store = desk
    before = c.get(URL).json()
    options = c.get(URL + "/options/1046").json()
    assert options["refused"]["m3"] == "Нет навыка"
    # Assigning the recommendation to m1 is an ordinary confirmation. A drag
    # onto the same row must not create a transfer preview.
    assert c.get(URL + "/preview", params=dict(job="1046", worker="m1", revision=0)).status_code == 422
    for payload in [move(0, "m3"), {**move(0), "reason":"  "}]:
        assert c.post(URL, json=payload).status_code >= 400
        assert c.get(URL).json() == before
    c.post(URL, json=move(0)).raise_for_status()
    assert c.post(URL, json=move(1)).status_code == 409
    stale_ticket = store.apply().jobs["1046"].ticket
    for i, action in enumerate(("accept", "done"), 1):
        c.post(URL, json=dict(action=action, revision=i, key="1046", worker="m6")).raise_for_status()
        state = c.get(URL).json()
        assert c.post(URL, json=move(i+1, "m1")).status_code == 409
        assert c.get(URL + "/preview", params=dict(job="1046", worker="m1", revision=i+1)).status_code == 409
        assert c.post(URL, json=dict(action="undo", revision=i+1)).status_code == 409
        assert c.get(URL).json() == state
        assert store.apply().jobs["1046"].ticket == stale_ticket
    assert state["schedule"]["m6"]["closed"] == ["1046"]


def test_empty_and_absent_workers_have_different_availability():
    d = demo()
    person = deepcopy(d.workers["m6"])
    person.id = "spare"
    person.start = "12:00"
    d.workers[person.id] = person
    assert view(d)["schedule"]["spare"]["free"] == [(720, 1080)]
    command(d, "absence", worker=person.id)
    assert not view(d)["schedule"]["spare"]["free"]
