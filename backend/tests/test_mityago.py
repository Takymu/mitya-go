from datetime import datetime, date
import io
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from planner.dispatch import api, bot
from planner.dispatch.imports import example, parse
from planner.dispatch.models import NOVOSIBIRSK
from planner.dispatch.planning import Planner
from planner.dispatch.service import Store, assign, command, demo, mark, view


@pytest.fixture
def client_shift(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "store", Store(tmp_path / "test.sqlite"))
    app = FastAPI()
    app.include_router(api.router)
    return TestClient(app)


@pytest.mark.parametrize("ext", ["csv", "xlsx"])
def test_import_and_confirm(client_shift, ext):
    path = "/api/dispatch"
    files = {field: (f"{field}.{ext}", io.BytesIO(example(field, ext))) for field in ("masters", "orders")}
    r = client_shift.post(path + "/import", data={"revision": 0, "day": "2026-12-22"}, files=files)
    assert r.status_code == 200 and not r.json()["routes"]
    result = client_shift.post(path, json={"revision": 1, "action": "plan"}).json()
    assert len(result["jobs"]) == 12 and len(result["workers"]) == 6
    assert all(j["proposed"] and not j["owner"] for j in result["jobs"])
    assert result["report"]["travel"] == 175 and result["report"]["historical"] == 205
    assert result["report"]["travel"] == sum(leg["minutes"] for legs in result["geometry"].values() for leg in legs)
    assert client_shift.post(path, json={"revision": 1, "action": "confirm"}).status_code == 409
    assert client_shift.post(path, json={"revision": 2, "action": "confirm"}).json()["report"]["assignments"] == 12
    assert client_shift.get(path).json()["revision"] == 3


def test_bad_import_does_not_change_live_data(client_shift):
    path = "/api/dispatch"
    before = client_shift.get(path).json()
    r = client_shift.post(path + "/import", data={"revision": 0, "day": "2026-12-22"},
                          files={"orders": ("err.csv", b"id,title\n1,foo")})
    assert r.status_code == 422 and "lat" in r.text
    assert client_shift.get(path).json() == before


def test_rules_manual_and_deadline():
    day = demo()
    job = day.jobs["1042"]
    day.workers["m1"].permits["Вода"] = date(2000, 1, 1)
    day.workers["m2"].start = "12:00"
    day.workers["m4"].absent = True
    p = Planner(day)
    choices, reason = p.options(job)
    assert [c.worker for c in choices] == ["m6"] and "истёк" in reason
    p.rebuild()
    assert day.proposals["1042"] == "m6"
    with pytest.raises(ValueError):
        assign(day, job, "m1", "Хочу")
    job.end = "09:05"
    p = Planner(day)
    p.rebuild()
    assert "1042" not in day.proposals and "окончание" in p.options(job)[1]


def test_manual_change_persisted_and_missed_visit():
    day = demo()
    job = day.jobs["1042"]
    with pytest.raises(ValueError):
        assign(day, job, "m6", "")
    assign(day, job, "m6", "Ключи у Павла")
    assert day.log[-1].reason == "Ключи у Павла" and view(day)["report"]["unchanged"] == 0
    with pytest.raises(ValueError):
        mark(day, job, "m6", "done")
    with pytest.raises(ValueError):
        mark(day, job, "m1", "accept")
    job.assigned = time.time() - 901
    assert view(day)["jobs"][0]["reminder"]
    mark(day, job, "m6", "accept")
    mark(day, job, "m6", "fail", "Нет доступа")
    assert job.status == "deferred" and not job.owner
    command(day, "retry", job.id)
    assert job.id in day.proposals and not job.owner


def test_absent_and_urgent_keep_other_confirmations():
    day = demo()
    command(day, "confirm")
    old = {j.id: j.owner for j in day.jobs.values()}
    job = day.jobs["1042"]
    mark(day, job, "m1", "accept")
    mark(day, job, "m1", "done")
    command(day, "absence", worker="m1")
    assert job.status == "done" and job.owner == "m1"
    assert day.jobs["1046"].owner == "" and day.proposals["1046"] != "m1"
    for j in day.jobs.values():
        if old[j.id] != "m1":
            assert j.owner == old[j.id]
    command(day, "new", data=dict(id="new", title="Авария", skill="Сантехника", permit="Вода",
            address="Сибирская, 40", lat=55.03584, lon=82.908392, start="09:00", end="10:15", duration=30, urgent=True))
    assert "new" in day.proposals and not day.jobs["new"].owner
    assert not Planner(day).evaluate().violations


def test_bot_round_trip_and_foreign_chat(tmp_path, monkeypatch):
    monkeypatch.setenv("MITYA_BOT_TOKEN", "test-token")
    db = Store(tmp_path / "day.sqlite")
    day = demo()
    day.demo = False
    day.day = datetime.now(NOVOSIBIRSK).date()
    monkeypatch.setattr(type(day), "now", lambda self: 540)
    assign(day, day.jobs["1042"], "m1", "")
    db.apply(lambda _: day)
    sent = []
    def call(method, **params):
        sent.append((method, params))
    bot.deliver(db, {"m1": 123}, call)
    assert sent[0][0] == "sendMessage"
    token = day.jobs["1042"].ticket
    assert token and token not in str(view(day))
    def click(chat, action):
        bot.handle(db, {"callback_query": {"data": token + ":" + action, "id": "test",
                    "message": {"chat": {"type": "private", "id": chat}, "message_id": 1}}},
                    {"123": "m1", "222": "m2"}, call)
    click(222, "accept")
    assert db.apply().jobs["1042"].status == "assigned"
    click(123, "accept")
    click(123, "done")
    assert db.apply().jobs["1042"].status == "done" and db.apply().log[-1].source == "telegram"


def test_demo_offline_and_empty_table():
    with pytest.raises(ValueError):
        parse("bad.xlsx", b"no", True)
    with pytest.raises(ValueError):
        parse("empty.csv", b"id,name\n", True)


@pytest.mark.slow
def test_peak_day():
    day = demo()
    day.workers = {str(i): p.model_copy(update={"id": str(i)})
                   for i, p in enumerate(list(day.workers.values()) * 17) if i < 100}
    day.jobs = {str(i): j.model_copy(update={"id": str(i)})
                for i, j in enumerate(list(day.jobs.values()) * 25)}
    day.routes, day.proposals = {}, {}
    start = time.perf_counter()
    p = Planner(day)
    p.rebuild()
    assert len(day.proposals) == 300 and not p.evaluate().violations
    print("300 × 100", time.perf_counter() - start)
    assert time.perf_counter() - start < 60
