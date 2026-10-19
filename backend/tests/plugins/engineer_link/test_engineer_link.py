import hashlib
import json
import sys
import time
import uuid
from functools import cache

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from planner.kernel.changes import Actor, CommandCall, Put
from planner.kernel.records import Day, Engineer, Point, PositionFact, StatusFact
from planner.kernel.runtime import commands, http, loader
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime, render
from planner.kernel.settings import Layer

from tests.kernel.runtime.test_end_to_end import module

CLOCK = "2026-10-19T08:00:00+03:00"
NOW_S = 8 * 3600
DAY = Day(id="d1", date="2026-10-19")
ENGINEERS = tuple(Engineer(id=f"e{index}", name=f"Инженер {index}", mode="car") for index in range(1, 5))
SECRET = "a-deployer-secret-of-enough-length"
BASE = "https://planner.example"
PLUGINS = ("field-http", "engineer-link")


def fact(event):
    if event["type"] == "status":
        return StatusFact(event["engineer_id"], event["order_id"], event["status"], event["at_s"], "field-http.push")
    return PositionFact(event["engineer_id"], event["at_s"], Point(55.7, 37.6), source="field-http.push")


def push(args, view):
    return [Put(fact(event)) for event in args["events"]]


def tracker(body, headers, view):
    return [Put(fact(event)) for event in json.loads(body)["events"]]


def crew(files, view):
    return [Put(Engineer(id="intruder", name="Чужой", mode="car"))]


FIELD_HTTP = module(
    "field-http",
    lambda api: [
        api.add("commands", push, key="push"),
        api.add("intake", tracker, key="tracker"),
        api.add("importers", crew, key="crew"),
    ],
    provides=("field-http", "field-events"),
)


def make_runtime(tmp_path, monkeypatch, settings):
    monkeypatch.setitem(sys.modules, FIELD_HTTP.__name__, FIELD_HTTP)
    deployer = Layer(name="deployer", plugins=PLUGINS, settings={"engineer-link": settings})
    registry = cache(lambda plugins: loader.load(plugins, deployer, tmp_path / "data", tmp_path / "cache"))
    store = open_store(tmp_path / "store", registry(PLUGINS).record_types())
    store.apply(DAY.id, Actor("kernel", "kernel"), "kernel.import", [Put(DAY), *map(Put, ENGINEERS)], CLOCK)
    return Runtime(store=store, registry=registry, deployer=deployer, clock=lambda: CLOCK)


def serve(runtime):
    app = FastAPI()
    app.include_router(http.router(runtime, commands.operations(runtime)))
    return TestClient(app)


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    return make_runtime(tmp_path, monkeypatch, {"secret": SECRET, "link_base": BASE})


@pytest.fixture
def client(runtime):
    return serve(runtime)


def headers(token):
    return {"Authorization": f"Bearer {token}"} if token else {"X-Session": "dispatcher"}


def command(client, name, token=None, **args):
    body = {"name": name, "args": args, "day_id": DAY.id, "request_id": uuid.uuid4().hex}
    return client.post("/api/commands", json=body, headers=headers(token))


def query(client, name, token=None, **args):
    return client.post(f"/api/queries/{name}", json=args, headers=headers(token))


def issued(client, engineer_id):
    answer = command(client, "engineer-link.issue", engineer_id=engineer_id)
    assert answer.status_code == 200
    return answer.json()["result"]


def token_of(link):
    return link["url"].split("#token=")[1]


def test_the_issued_link_opens_the_engineer_page_and_its_token_names_the_engineer(client):
    link = issued(client, "e1")

    assert link["url"].startswith(f"{BASE}/?page=engineer-app.day&engineers=e1#token=")
    assert query(client, "engineer-link.me", token_of(link)).json() == {"engineer_id": "e1"}


@pytest.mark.parametrize("anyone", [{}, {"X-Session": "dispatcher"}], ids=["no-headers", "session"])
def test_the_token_is_shown_only_in_the_issue_answer(client, anyone):
    token = token_of(issued(client, "e1"))

    asked = client.post("/api/queries/engineer-link.link", json={"engineer_id": "e1"}, headers=anyone)

    assert token not in asked.text


def test_the_device_record_the_journal_and_the_replies_keep_only_the_hash_of_the_token(client, tmp_path):
    token = token_of(issued(client, "e1"))

    head = (tmp_path / "store" / "store.json").read_text()
    days = "".join(path.read_text() for path in (tmp_path / "store" / "days").glob("*.json"))
    written = head + days

    assert token not in written and hashlib.sha256(token.encode()).hexdigest() in written


def test_a_token_that_was_never_issued_is_not_let_in(client):
    issued(client, "e1")

    assert query(client, "engineer-link.me", "a" * 64).status_code == 401


def test_a_new_link_replaces_the_old_token(client):
    old = token_of(issued(client, "e1"))
    new = token_of(issued(client, "e1"))

    assert query(client, "engineer-link.me", old).status_code == 401
    assert query(client, "engineer-link.me", new).json() == {"engineer_id": "e1"}


def test_a_revoked_device_is_not_let_in(client):
    token = token_of(issued(client, "e1"))

    assert command(client, "engineer-link.revoke", engineer_id="e1").status_code == 200

    assert query(client, "engineer-link.me", token).status_code == 401


def test_undo_never_brings_back_a_revoked_or_replaced_token(client):
    old = token_of(issued(client, "e1"))
    new = token_of(issued(client, "e1"))
    undo_issue = command(client, "kernel.undo")
    command(client, "engineer-link.revoke", engineer_id="e1")
    undo_revoke = command(client, "kernel.undo")

    assert reasons(undo_issue) == reasons(undo_revoke) == ["kernel.undo.final"]
    assert [query(client, "engineer-link.me", token).status_code for token in (old, new)] == [401, 401]


def reasons(response):
    assert response.status_code == 422
    return [reason["key"] for reason in response.json()["detail"]["reasons"]]


@pytest.mark.parametrize("settings", [{}, {"secret": "short"}], ids=["no-secret", "short-secret"])
def test_no_link_is_issued_without_a_long_enough_deployer_secret(tmp_path, monkeypatch, settings):
    client = serve(make_runtime(tmp_path, monkeypatch, settings))

    assert reasons(command(client, "engineer-link.issue", engineer_id="e1")) == ["engineer-link.secret.missing"]


@pytest.mark.parametrize("base", [None, "/", "planner.example"], ids=["no-base", "root", "no-scheme"])
def test_no_link_is_issued_without_a_full_server_address(tmp_path, monkeypatch, base):
    settings = {"secret": SECRET} | ({"link_base": base} if base else {})
    client = serve(make_runtime(tmp_path, monkeypatch, settings))

    assert reasons(command(client, "engineer-link.issue", engineer_id="e1")) == ["engineer-link.link-base.missing"]


def test_no_link_is_issued_for_an_engineer_who_is_not_in_the_day(client):
    assert reasons(command(client, "engineer-link.issue", engineer_id="e9")) == ["engineer-link.unknown-engineer"]


def position(engineer_id, at_s):
    return {"type": "position", "engineer_id": engineer_id, "at_s": at_s}


def test_a_device_sends_facts_for_its_own_engineer_and_undoes_them(client):
    token = token_of(issued(client, "e1"))

    sent = command(client, "field-http.push", token, events=[position("e1", NOW_S - 30)])
    online = badge_of(client, "e1")
    undone = command(client, "kernel.undo", token)

    assert (sent.status_code, online, undone.status_code) == (200, "engineer-link.online", 200)
    assert badge_of(client, "e1") == "engineer-link.never-seen"


@pytest.mark.parametrize("name", ["engineer-link.revoke", "engineer-link.issue"])
def test_a_device_let_in_before_its_link_was_replaced_writes_nothing(runtime, client, name):
    token = token_of(issued(client, "e1"))
    command(client, "field-http.push", token, events=[position("e1", NOW_S - 30)])
    bearer = Request({"type": "http", "headers": [(b"authorization", f"Bearer {token}".encode())]})
    device = http.request_actor(runtime, bearer)
    command(client, name, engineer_id="e1")
    events = {"events": [position("e1", NOW_S)]}
    push = CommandCall(name="field-http.push", args=events, day_id=DAY.id, request_id="late")
    undo = CommandCall(name="kernel.undo", day_id=DAY.id, request_id="late-undo")

    answers = [commands.execute(runtime, call, device) for call in (push, undo)]

    assert [[reason.key for reason in answer.reasons] for answer in answers] == [["engineer-link.token.missing"]] * 2


def badge_of(client, engineer_id):
    rows = query(client, "engineer-link.presence", day_id=DAY.id).json()
    return next(row["message"]["key"] for row in rows if row["engineer_id"] == engineer_id)


@pytest.mark.parametrize(
    "events",
    [[position("e2", NOW_S)], [position("e1", NOW_S), position("e2", NOW_S)]],
    ids=["other", "mixed"],
)
def test_a_device_cannot_send_facts_for_another_engineer(client, events):
    token = token_of(issued(client, "e1"))

    assert reasons(command(client, "field-http.push", token, events=events)) == ["engineer-link.token.other-engineer"]


def imported(client, token):
    files, day = [("files", ("crew.csv", b"x"))], {"day_id": DAY.id}
    started = client.post("/api/imports/field-http.crew", params=day, files=files, headers=headers(token))
    state = f"/api/operations/{started.json()['id']}"
    deadline = time.monotonic() + 5
    while (operation := client.get(state).json())["state"] == "running" and time.monotonic() < deadline:
        time.sleep(0.01)
    return operation["state"]


def test_a_device_cannot_import_into_a_day(client):
    token = token_of(issued(client, "e1"))

    assert (imported(client, token), imported(client, None)) == ("failed", "done")


@pytest.mark.parametrize("name", ["engineer-link.issue", "engineer-link.revoke"])
def test_a_device_cannot_run_a_dispatcher_command_even_for_its_own_engineer(client, name):
    token = token_of(issued(client, "e1"))

    assert reasons(command(client, name, token, engineer_id="e1")) == ["engineer-link.token.command"]


def test_a_device_sends_its_own_engineer_to_intake_but_not_another(client):
    token = token_of(issued(client, "e1"))

    def sent(engineer_id, auth):
        body = json.dumps({"events": [position(engineer_id, NOW_S - 30)]})
        return client.post("/api/intake/field-http.tracker", content=body, headers=headers(auth))

    own, other, anonymous = sent("e1", token), sent("e2", token), sent("e1", None)

    assert own.status_code == 200 and badge_of(client, "e1") == "engineer-link.online"
    assert reasons(other) == ["engineer-link.token.other-engineer"] and anonymous.status_code == 401


def test_presence_tells_who_of_the_linked_engineers_is_online_by_the_last_fact(client):
    for engineer_id in ("e1", "e2", "e3"):
        issued(client, engineer_id)
    status = {"type": "status", "engineer_id": "e2", "order_id": "o1", "status": "arrived", "at_s": NOW_S - 600}
    events = [position("e1", NOW_S - 30), status, position("e3", NOW_S + 300), position("e4", NOW_S - 10)]
    command(client, "field-http.push", events=events)

    answer = query(client, "engineer-link.presence", day_id=DAY.id).json()

    rows = [(row["engineer_id"], row["linked"], row["online"], row["last_seen_s"], row["message"]) for row in answer]

    assert rows == [
        ("e1", True, True, NOW_S - 30, {"key": "engineer-link.online", "params": {}}),
        ("e2", True, False, NOW_S - 600, {"key": "engineer-link.offline", "params": {"minutes": 10}}),
        ("e3", True, False, None, {"key": "engineer-link.never-seen", "params": {}}),
        ("e4", False, False, NOW_S - 10, {"key": "engineer-link.not-linked", "params": {}}),
    ]
    assert answer[0]["source"] == "field-http.push"


@pytest.mark.parametrize("settings", [{"secret": SECRET[::-1]}, {}], ids=["rotated", "removed"])
def test_after_the_secret_changes_or_is_removed_no_issued_token_is_let_in(tmp_path, monkeypatch, client, settings):
    token = token_of(issued(client, "e1"))
    changed = serve(make_runtime(tmp_path, monkeypatch, settings))

    assert query(changed, "engineer-link.me", token).status_code == 401


def test_a_request_without_a_device_token_names_no_engineer(client):
    assert reasons(query(client, "engineer-link.me")) == ["engineer-link.token.missing"]


def test_an_engineer_silent_for_less_than_a_minute_is_shown_offline_for_a_minute(tmp_path, monkeypatch):
    client = serve(make_runtime(tmp_path, monkeypatch, {"secret": SECRET, "link_base": BASE, "online_after_s": 20}))
    issued(client, "e1")
    command(client, "field-http.push", events=[position("e1", NOW_S - 40)])

    row = query(client, "engineer-link.presence", day_id=DAY.id).json()[0]

    assert row["message"] == {"key": "engineer-link.offline", "params": {"minutes": 1}}


def test_presence_badges_read_in_dispatcher_russian(client):
    issued(client, "e1")
    command(client, "field-http.push", events=[position("e1", NOW_S - 600)])
    words = client.get("/api/i18n/ru").json()["engineer-link"]

    answer = query(client, "engineer-link.presence", day_id=DAY.id).json()

    badges = [render(words[row["message"]["key"].partition(".")[2]], row["message"]["params"]) for row in answer]
    assert badges[:2] == ["Нет связи 10 мин", "Устройство не привязано"]


def test_the_plugin_is_off_without_field_http(tmp_path):
    deployer = Layer(name="deployer", plugins=("engineer-link",))

    registry = loader.load(("engineer-link",), deployer, tmp_path / "data", tmp_path / "cache")

    assert not registry.statuses["engineer-link"].enabled
