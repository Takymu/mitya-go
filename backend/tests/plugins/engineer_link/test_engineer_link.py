import base64
import errno
import hashlib
import json
import logging
import os
import shutil
import stat
import sys
import time
import uuid
from dataclasses import replace
from functools import cache
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from planner.kernel.changes import Actor, CommandCall, Committed, Put
from planner.kernel.records import Day, Engineer, Plan, Point, PositionFact, StatusFact
from planner.kernel.runtime import commands, http, loader
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime, render
from planner.kernel.settings import Layer, VariantParams

from tests.kernel.runtime.test_end_to_end import module

CLOCK = "2026-10-19T08:00:00+03:00"
NOW_S = 8 * 3600
DAY = Day(id="d1", date="2026-10-19")
ENGINEERS = tuple(Engineer(id=f"e{index}", name=f"Инженер {index}", mode="car") for index in range(1, 5))
CREW = tuple(replace(engineer, vehicle_id="v1") if engineer.id in ("e1", "e2") else engineer for engineer in ENGINEERS)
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


def make_runtime(tmp_path, monkeypatch, settings, engineers=ENGINEERS, toy=True):
    if toy:
        monkeypatch.setitem(sys.modules, FIELD_HTTP.__name__, FIELD_HTTP)
    deployer = Layer(name="deployer", plugins=PLUGINS, settings={"engineer-link": settings})
    registry = cache(lambda plugins: loader.load(plugins, deployer, tmp_path / "data", tmp_path / "cache"))
    store = open_store(tmp_path / "store", registry(PLUGINS).record_types())
    store.apply(DAY.id, Actor("kernel", "kernel"), "kernel.import", [Put(DAY), *map(Put, engineers)], CLOCK)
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


@pytest.fixture
def field(tmp_path, monkeypatch):
    return serve(make_runtime(tmp_path, monkeypatch, {"secret": SECRET, "link_base": BASE}, CREW, toy=False))


def headers(token):
    return {"Authorization": f"Bearer {token}"} if token else {"X-Session": "dispatcher"}


def command(client, name, token=None, plan=None, **args):
    body = {"name": name, "args": args, "day_id": DAY.id, "request_id": uuid.uuid4().hex}
    body |= {"plan_id": plan.id, "expected_version": plan.version} if plan else {}
    return client.post("/api/commands", json=body, headers=headers(token))


def query(client, name, token=None, **args):
    return client.post(f"/api/queries/{name}", json=args, headers=headers(token))


def issued(client, engineer_id):
    answer = command(client, "engineer-link.issue", engineer_id=engineer_id)
    assert answer.status_code == 200
    return answer.json()["result"]


def token_of(link):
    return link["url"].split("#token=")[1]


def test_links_for_the_same_engineer_are_isolated_by_day(runtime):
    other = Day(id="d2", date=DAY.date)
    dispatcher = Actor("session", "dispatcher")
    runtime.store.apply(other.id, dispatcher, "kernel.import", [Put(other), *map(Put, ENGINEERS)], CLOCK)

    def execute(day_id, name, actor=dispatcher, **args):
        call = CommandCall(name=name, day_id=day_id, args=args, request_id=uuid.uuid4().hex)
        return commands.execute(runtime, call, actor)

    def resolve(token):
        view = commands._query_view(runtime, {}, dispatcher)
        return commands.resolve_actor(view, token, "")

    first = execute(DAY.id, "engineer-link.issue", engineer_id="e1")
    token = token_of(first.result)
    assert commands.ask(runtime, "engineer-link.presence", {"day_id": other.id}, dispatcher)[0]["linked"] is False
    second = execute(other.id, "engineer-link.issue", engineer_id="e1")
    own, foreign = resolve(token), resolve(token_of(second.result))
    assert own is not None and foreign is not None
    assert own.subject == foreign.subject == "e1"
    assert isinstance(execute(DAY.id, "field-http.push", own, events=[position("e1", NOW_S)]), Committed)
    denied = execute(other.id, "field-http.push", own, events=[position("e1", NOW_S)])
    assert [reason.key for reason in denied.reasons] == ["engineer-link.token.missing"]
    assert runtime.store.records(other.id).all(PositionFact) == ()
    execute(other.id, "engineer-link.revoke", engineer_id="e1")
    assert resolve(token) == own
    assert resolve(token_of(second.result)) is None


def test_the_issued_link_opens_the_engineer_page_and_its_token_names_the_engineer(client, runtime):
    newer = Day(id="d2", date="2026-10-20")
    runtime.store.apply(newer.id, Actor("kernel", "kernel"), "kernel.import", [Put(newer), *map(Put, ENGINEERS)], CLOCK)
    statuses = client.get("/api/plugins").json()
    assert [status["manifest"]["frontend"] for status in statuses if status["manifest"]["id"] == "engineer-link"] == [True]
    link = issued(client, "e1")

    assert parse_qs(urlsplit(link["url"]).query)["day"] == [DAY.id]
    assert link["url"].startswith(f"{BASE}/?page=engineer-app.day&day={DAY.id}&engineers=e1#token=")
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


@pytest.mark.parametrize("secret", ["short", "я" * 16], ids=["ascii", "16-letters-in-32-bytes"])
def test_no_link_is_issued_with_a_too_short_deployer_secret(tmp_path, monkeypatch, secret):
    client = serve(make_runtime(tmp_path, monkeypatch, {"secret": secret, "link_base": BASE}))

    assert reasons(command(client, "engineer-link.issue", engineer_id="e1")) == ["engineer-link.secret.missing"]


@pytest.mark.parametrize("base", ["/", "planner.example"], ids=["root", "no-scheme"])
def test_no_link_is_issued_without_a_full_server_address(tmp_path, monkeypatch, base):
    settings = {"secret": SECRET} | ({"link_base": base} if base else {})
    client = serve(make_runtime(tmp_path, monkeypatch, settings))

    assert reasons(command(client, "engineer-link.issue", engineer_id="e1")) == ["engineer-link.link-base.missing"]


@pytest.mark.parametrize("base", [None, "", "https://mobile.example/field/"], ids=["missing", "empty", "override"])
def test_the_link_uses_the_request_base_unless_the_deployer_overrides_it(tmp_path, monkeypatch, base):
    settings = {"secret": SECRET} | ({"link_base": base} if base is not None else {})
    client = serve(make_runtime(tmp_path, monkeypatch, settings))
    client.base_url = "https://dispatcher.example:8443"

    link = issued(client, "e1")

    expected = (base or str(client.base_url)).rstrip("/")
    assert link["url"].startswith(f"{expected}/?page=engineer-app.day&day={DAY.id}&engineers=e1#token=")
    assert query(client, "engineer-link.me", token_of(link)).json() == {"engineer_id": "e1"}


def test_the_shipped_deployer_issues_links_for_the_request_server(tmp_path, monkeypatch):
    tracked = tmp_path / "shipped" / "deployer.json"
    tracked.parent.mkdir()
    tracked.write_bytes(loader.DEPLOYER_FILE.read_bytes())
    shipped = loader.deployer_layer(tracked).settings.get("engineer-link", {})
    client = serve(make_runtime(tmp_path, monkeypatch, shipped))

    link = issued(client, "e1")

    assert link["url"].startswith(f"http://testserver/?page=engineer-app.day&day={DAY.id}&engineers=e1#token=")
    assert query(client, "engineer-link.presence", day_id=DAY.id).json()[0]["linked"] is True


def test_the_dispatcher_origin_overrides_the_proxy_host(tmp_path, monkeypatch):
    client = serve(make_runtime(tmp_path, monkeypatch, {}))
    client.base_url = "http://127.0.0.1:8000"

    answer = command(client, "engineer-link.issue", engineer_id="e1", page_origin="http://localhost:5173")
    link = answer.json()["result"]

    assert link["url"].startswith(f"http://localhost:5173/?page=engineer-app.day&day={DAY.id}&engineers=e1#token=")
    assert query(client, "engineer-link.me", token_of(link)).json() == {"engineer_id": "e1"}


def test_the_deployer_base_overrides_the_dispatcher_origin(client):
    answer = command(client, "engineer-link.issue", engineer_id="e1", page_origin="http://localhost:5173")

    assert answer.json()["result"]["url"].startswith(f"{BASE}/?page=")


@pytest.mark.parametrize(
    "origin",
    [
        "javascript:alert(1)",
        "https://example.com/path",
        "https://example.com/?token=x",
        "https://user@example.com",
        "https://example.com/#x",
        "https://example.com:bad",
        "https://example.com\n",
        {"host": "example.com"},
    ],
)
def test_invalid_dispatcher_origins_do_not_issue_a_link(tmp_path, monkeypatch, origin):
    client = serve(make_runtime(tmp_path, monkeypatch, {}))

    answer = command(client, "engineer-link.issue", engineer_id="e1", page_origin=origin)

    assert reasons(answer) == ["engineer-link.link-base.missing"]
    assert query(client, "engineer-link.presence", day_id=DAY.id).json()[0]["linked"] is False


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


def track(client, token, device, *times, extra=None):
    points = [{"time": at, "lat": 55.75, "lon": 37.6} for at in times]
    sent = json.dumps({"device": device, "points": points})
    return client.post("/api/intake/field-http.tracker", content=sent, headers=headers(token) | (extra or {}))


def test_a_device_gets_the_tracker_count_back_for_points_that_bring_no_new_fact(field):
    token = token_of(issued(field, "e3"))
    track(field, token, "e3", "2026-10-19T07:59:00+03:00")

    resent = track(field, token, "e3", "2026-10-19T07:59:00+03:00", extra={"X-Retry": "1"})
    yesterday = track(field, token, "e3", "2026-10-18T07:59:00+03:00")
    empty = track(field, token, "e3")

    assert [answer.json()["result"] for answer in (resent, yesterday, empty)] == [
        {"accepted": 0, "duplicates": 1, "outside": 0},
        {"accepted": 0, "duplicates": 0, "outside": 1},
        {"accepted": 0, "duplicates": 0, "outside": 0},
    ]


@pytest.mark.parametrize(
    ("device", "reason"),
    [(None, "field-http.bad-batch"), ("x9", "field-http.unknown-device"), ("v1", "field-http.foreign-device")],
    ids=["bad-body", "unknown", "foreign"],
)
def test_a_tracker_body_refused_by_field_http_keeps_its_reason(field, device, reason):
    token = token_of(issued(field, "e3"))
    body = "{not json" if device is None else json.dumps({"device": device, "points": []})

    sent = field.post("/api/intake/field-http.tracker", content=body, headers=headers(token))

    assert reasons(sent) == [reason]


def test_a_crew_member_device_sends_the_car_tracker_for_the_whole_crew(field):
    token = token_of(issued(field, "e2"))

    answer = track(field, token, "v1", "2026-10-19T07:59:00+03:00")

    assert answer.json()["result"] == {"accepted": 2, "duplicates": 0, "outside": 0}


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
def test_after_the_secret_changes_or_is_removed_no_issued_token_is_let_in(tmp_path, monkeypatch, runtime, client, settings):
    token = token_of(issued(client, "e1"))
    runtime.store.close()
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


def generated(tmp_path):
    return next((tmp_path / "cache" / "engineer-link").iterdir())


def test_without_a_deployer_secret_links_work_and_survive_a_restart(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, {"link_base": BASE})
    first = serve(runtime)
    token = token_of(issued(first, "e1"))
    runtime.store.close()
    restarted = serve(make_runtime(tmp_path, monkeypatch, {"link_base": BASE}))

    assert query(restarted, "engineer-link.me", token).json() == {"engineer_id": "e1"}


def test_links_presence_and_revocation_survive_backend_restarts(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, {})
    client = serve(runtime)
    live = command(client, "engineer-link.issue", engineer_id="e1", page_origin="http://localhost:5173").json()["result"]
    revoked = token_of(issued(client, "e2"))
    command(client, "field-http.push", token_of(live), events=[position("e1", NOW_S - 30)])
    command(client, "engineer-link.revoke", engineer_id="e2")
    runtime.store.close()

    restarted_runtime = make_runtime(tmp_path, monkeypatch, {})
    restarted = serve(restarted_runtime)

    assert parse_qs(urlsplit(live["url"]).query) == {
        "page": ["engineer-app.day"], "day": [DAY.id], "engineers": ["e1"]
    }
    assert query(restarted, "engineer-link.me", token_of(live)).json() == {"engineer_id": "e1"}
    assert badge_of(restarted, "e1") == "engineer-link.online"
    assert badge_of(restarted, "e2") == "engineer-link.not-linked"
    assert query(restarted, "engineer-link.me", revoked).status_code == 401
    command(restarted, "engineer-link.revoke", engineer_id="e1")
    restarted_runtime.store.close()
    final = serve(make_runtime(tmp_path, monkeypatch, {}))

    assert query(final, "engineer-link.me", token_of(live)).status_code == 401
    assert badge_of(final, "e1") == "engineer-link.not-linked"


def assert_private(path):
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        return
    import win32api
    import win32con
    import win32file
    import win32security as security

    token = security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    try:
        account = security.GetTokenInformation(token, security.TokenUser)[0]
    finally:
        token.Close()
    sd = security.GetNamedSecurityInfo(str(path), security.SE_FILE_OBJECT, security.DACL_SECURITY_INFORMATION)
    assert sd.GetSecurityDescriptorControl()[0] & security.SE_DACL_PROTECTED
    acl = sd.GetSecurityDescriptorDacl()
    assert acl.GetAceCount() == 1
    flags, access, sid = acl.GetAce(0)
    assert flags == (security.ACCESS_ALLOWED_ACE_TYPE, 0)
    assert access == win32file.FILE_ALL_ACCESS
    assert sid == account


def test_the_generated_secret_is_32_bytes_readable_only_by_the_owner(tmp_path, monkeypatch):
    issued(serve(make_runtime(tmp_path, monkeypatch, {"link_base": BASE})), "e1")

    files = list((tmp_path / "cache" / "engineer-link").iterdir())

    assert len(files) == 1 and len(files[0].read_bytes()) == 32
    assert_private(files[0])


@pytest.mark.parametrize("code", [errno.EPERM, errno.ENOTSUP], ids=["vfat", "cifs"])
def test_links_work_where_the_file_system_has_no_hard_links(tmp_path, monkeypatch, code):
    def no_hard_links(source, target):
        raise OSError(code, os.strerror(code))

    monkeypatch.setattr(os, "link", no_hard_links)
    client = serve(make_runtime(tmp_path, monkeypatch, {"link_base": BASE}))

    token = token_of(issued(client, "e1"))

    files = list((tmp_path / "cache" / "engineer-link").iterdir())
    assert [(path.name, len(path.read_bytes())) for path in files] == [("secret", 32)]
    assert_private(files[0])
    assert query(client, "engineer-link.me", token).json() == {"engineer_id": "e1"}


def test_a_failed_secret_write_without_hard_links_refuses_only_that_link(tmp_path, monkeypatch):
    fdopen = os.fdopen

    def full_disk(descriptor, *args):
        monkeypatch.setattr(os, "fdopen", fdopen)
        os.close(descriptor)
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

    def no_hard_links(source, target):
        raise OSError(errno.EPERM, os.strerror(errno.EPERM))

    def no_hard_links_and_then_a_full_disk(source, target):
        monkeypatch.setattr(os, "link", no_hard_links)
        monkeypatch.setattr(os, "fdopen", full_disk)
        no_hard_links(source, target)

    monkeypatch.setattr(os, "link", no_hard_links_and_then_a_full_disk)
    client = serve(make_runtime(tmp_path, monkeypatch, {"link_base": BASE}))

    refused = command(client, "engineer-link.issue", engineer_id="e1")
    token = token_of(issued(client, "e1"))

    assert reasons(refused) == ["engineer-link.secret.unavailable"]
    assert len(generated(tmp_path).read_bytes()) == 32
    assert query(client, "engineer-link.me", token).json() == {"engineer_id": "e1"}


def test_each_installation_generates_its_own_secret(tmp_path, monkeypatch):
    for name in ("a", "b"):
        issued(serve(make_runtime(tmp_path / name, monkeypatch, {"link_base": BASE})), "e1")

    assert generated(tmp_path / "a").read_bytes() != generated(tmp_path / "b").read_bytes()


def test_a_configured_deployer_secret_wins_over_the_generated_one(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, {"link_base": BASE})
    token = token_of(issued(serve(runtime), "e1"))
    runtime.store.close()
    configured = serve(make_runtime(tmp_path, monkeypatch, {"secret": SECRET, "link_base": BASE}))
    new = token_of(issued(configured, "e1"))

    assert query(configured, "engineer-link.me", token).status_code == 401
    assert query(configured, "engineer-link.me", new).json() == {"engineer_id": "e1"}


def forms(secret):
    return [secret.hex(), base64.b64encode(secret).decode(), base64.urlsafe_b64encode(secret).decode()]


def planned(runtime, plan_id):
    plan = Plan(id=plan_id, day_id=DAY.id, version=1, routes={}, params=VariantParams(plugins=(*PLUGINS, "export")))
    runtime.store.apply(DAY.id, Actor("kernel", "kernel"), "kernel.plan", [Put(plan)], CLOCK)
    return plan


def test_the_generated_secret_is_never_shown_or_written_anywhere_else(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    runtime = make_runtime(tmp_path, monkeypatch, {"link_base": BASE})
    client = serve(runtime)
    planned(runtime, "p1")
    link = issued(client, "e1")
    token = token_of(link)
    answers = [
        json.dumps(link),
        query(client, "engineer-link.me", token).text,
        query(client, "engineer-link.presence", day_id=DAY.id).text,
        client.get("/api/plugins", headers=headers(None)).text,
        client.get("/api/exports/export.json", params={"plan_id": "p1"}, headers=headers(None)).text,
    ]
    secret = generated(tmp_path).read_bytes()
    stored = b"".join(path.read_bytes() for path in (tmp_path / "store").rglob("*") if path.is_file())
    shown = "".join(answers) + caplog.text

    assert "сценарий" in answers[-1]
    assert not any(form in shown or form.encode() in stored for form in forms(secret))
    assert secret not in stored


def test_removing_the_generated_secret_revokes_old_links_and_new_ones_work_in_every_variant(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, {"link_base": BASE})
    client = serve(runtime)
    old = token_of(issued(client, "e1"))
    generated(tmp_path).unlink()

    answer = command(client, "engineer-link.issue", plan=planned(runtime, "p1"), engineer_id="e2")
    new = token_of(answer.json()["result"])

    assert query(client, "engineer-link.me", old).status_code == 401
    assert query(client, "engineer-link.me", new).json() == {"engineer_id": "e2"}


def test_links_work_again_after_the_cache_folder_is_removed_while_the_server_runs(tmp_path, monkeypatch):
    client = serve(make_runtime(tmp_path, monkeypatch, {"link_base": BASE}))
    issued(client, "e1")
    shutil.rmtree(tmp_path / "cache")

    token = token_of(issued(client, "e2"))

    assert query(client, "engineer-link.me", token).json() == {"engineer_id": "e2"}


def test_a_secret_file_that_was_unreadable_at_start_works_once_it_is_readable(tmp_path, monkeypatch):
    folder = tmp_path / "cache" / "engineer-link"
    (folder / "secret").mkdir(parents=True)
    client = serve(make_runtime(tmp_path, monkeypatch, {"link_base": BASE}))
    (folder / "secret").rmdir()

    token = token_of(issued(client, "e1"))

    assert query(client, "engineer-link.me", token).json() == {"engineer_id": "e1"}


def test_an_unreadable_secret_file_refuses_links_without_failing_the_plugin(tmp_path, monkeypatch):
    (tmp_path / "cache" / "engineer-link" / "secret").mkdir(parents=True)
    client = serve(make_runtime(tmp_path, monkeypatch, {"link_base": BASE}))

    assert reasons(command(client, "engineer-link.issue", engineer_id="e1")) == ["engineer-link.secret.unavailable"]


def secret_file(tmp_path, content, mode=0o600):
    path = tmp_path / "cache" / "engineer-link" / "secret"
    path.parent.mkdir(parents=True)
    path.write_bytes(content)
    path.chmod(mode)
    return path


@pytest.mark.parametrize("content", [b"", b"k" * 31], ids=["empty", "31-bytes"])
def test_a_short_secret_file_refuses_links_names_the_file_in_the_log_and_stays_as_it_is(
    tmp_path, monkeypatch, caplog, content
):
    path = secret_file(tmp_path, content)
    client = serve(make_runtime(tmp_path, monkeypatch, {"link_base": BASE}))

    answer = command(client, "engineer-link.issue", engineer_id="e1")

    assert reasons(answer) == ["engineer-link.secret.unavailable"]
    assert str(path) in caplog.text and path.read_bytes() == content


def test_a_secret_file_readable_by_others_is_closed_to_the_owner_with_a_warning(tmp_path, monkeypatch, caplog):
    path = secret_file(tmp_path, b"k" * 32, mode=0o644)
    client = serve(make_runtime(tmp_path, monkeypatch, {"link_base": BASE}))

    token = token_of(issued(client, "e1"))

    assert_private(path)
    assert path.read_bytes() == b"k" * 32
    assert str(path) in caplog.text
    assert query(client, "engineer-link.me", token).json() == {"engineer_id": "e1"}


def test_when_the_system_cannot_restrict_permissions(tmp_path, monkeypatch, caplog):
    path = secret_file(tmp_path, b"k" * 32, mode=0o644)
    client = serve(make_runtime(tmp_path, monkeypatch, {"link_base": BASE}))
    if os.name == "nt":
        import win32security

        monkeypatch.setattr(win32security, "SetSecurityInfo", lambda *args: None)
        refused = command(client, "engineer-link.issue", engineer_id="e1")
        assert reasons(refused) == ["engineer-link.secret.unavailable"]
        assert path.read_bytes() == b"k" * 32
        return
    monkeypatch.setattr(os, "chmod", lambda *args, **kwargs: None)

    token = token_of(issued(client, "e1"))
    answers = [query(client, "engineer-link.me", token).json() for _ in range(3)]

    assert answers == [{"engineer_id": "e1"}] * 3
    assert [str(path) in record.getMessage() for record in caplog.records].count(True) == 1


def test_the_link_secret_refusals_read_in_dispatcher_russian(client):
    words = client.get("/api/i18n/ru").json()["engineer-link"]

    assert "файл секрета ссылок" in words["secret.unavailable"]
