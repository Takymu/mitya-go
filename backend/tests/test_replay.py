"""Повтор дня: детерминированный генератор, происшествия, схема приёма и сквозной прогон через HTTP."""

from __future__ import annotations

import importlib.util
import json
import math
import sys
import tempfile
from contextlib import nullcontext
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from functools import cache
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from planner.kernel.changes import Put
from planner.kernel.records import Day
from planner.kernel.runtime import commands, http, loader
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime
from planner.plugins.field_http.intake import EVENT, Track, local_time
from planner.plugins.field_sim.replay_gen import (
    ARRIVED,
    DEPARTED,
    EARLY_FINISH,
    FINISHED,
    FIRE_PRESET,
    FORGOT_ARRIVED,
    INTERRUPTED,
    KINDS,
    NEW_ORDER,
    NOT_HOME,
    REFUSE,
    SIGNAL_GAP,
    STARTED,
    TRAFFIC,
    Coords,
    DayReplay,
    EngineerDay,
    Incident,
    Stop,
    check_clean,
    default_incidents,
    generate,
    parse_incidents,
    place_incidents,
    read_day,
)
from planner.plugins.field_sim.replay_play import REVOKE, check_ready, play, read_replay

from tests.kernel.runtime.test_end_to_end import (
    CLOCK,
    DAY,
    DISPATCHER,
    ENGINEERS,
    ORDERS,
    TOYS,
)
from tests.plugins.field_sim.kernel import DATA, SOLVING, selected_plan

SECRET = "a-deployer-secret-of-enough-length"
BASE = "http://test"
FIELD_PLUGINS = (*SOLVING, "field-http", "engineer-link")
BASE_POINT = (55.700, 37.700)


def at(hour: int, minute: int = 0, second: int = 0) -> int:
    return hour * 3600 + minute * 60 + second


def spot(north: float, east: float) -> Coords:
    return BASE_POINT[0] + north / 111.0, BASE_POINT[1] + east / 63.0


def stop(order_id: str, point: Coords, depart: str, arrive: str, start: str, finish: str) -> Stop:
    return Stop(order_id, point, *_seconds(depart, arrive, start, finish))


def _seconds(*times: str) -> tuple[int, int, int, int]:
    return tuple(at(*map(int, value.split(":"))) for value in times)


def toy_day() -> DayReplay:
    """Два инженера по два визита: у второго первый визит с ожиданием клиента."""
    first = EngineerDay(
        "e1",
        (
            stop("o1", spot(1, 0), "09:00", "09:20", "09:20", "09:50"),
            stop("o2", spot(2, 0), "10:00", "10:20", "10:20", "10:50"),
        ),
        ((BASE_POINT, spot(1, 0)), (spot(1, 0), spot(2, 0))),
    )
    second = EngineerDay(
        "e2",
        (
            stop("o3", spot(3, 0), "09:00", "09:30", "10:00", "10:30"),
            stop("o4", spot(4, 0), "11:00", "11:20", "11:20", "11:50"),
        ),
        ((BASE_POINT, spot(3, 0)), (spot(3, 0), spot(4, 0))),
    )
    return DayReplay("2026-10-19", "Europe/Moscow", (first, second))


def events(replay, engineer_id: str | None = None, order_id: str | None = None) -> list[tuple[str, str, int]]:
    return [
        (event.order_id, event.status, event.at_s)
        for who, event in replay.statuses()
        if (engineer_id is None or who == engineer_id) and (order_id is None or event.order_id == order_id)
    ]


def event_at(replay, engineer_id: str, order_id: str, status: str) -> int:
    return next(at_s for who, item, at_s in events(replay, engineer_id, order_id) if item == status)


def distance_m(a: Coords, b: Coords) -> float:
    lat = math.radians((a[0] + b[0]) / 2)
    return math.hypot((a[0] - b[0]) * 111_320, (a[1] - b[1]) * 111_320 * math.cos(lat))


TOY_SCRIPT = (Incident(TRAFFIC, engineer=0, visit=1), Incident(FORGOT_ARRIVED, engineer=1, visit=0), Incident(NEW_ORDER))


def test_the_demo_script_names_every_incident_and_any_kind_can_be_chosen_by_name():
    assert [incident.kind for incident in default_incidents()] == list(KINDS)
    assert {incident.engineer for incident in default_incidents()} == {None}
    assert [incident.kind for incident in parse_incidents("traffic,not-home")] == [TRAFFIC, NOT_HOME]
    assert parse_incidents("none") == ()


def test_the_same_seed_gives_the_same_file_and_another_seed_changes_the_noise():
    first = generate(toy_day(), 7, TOY_SCRIPT).to_jsonl()
    again = generate(toy_day(), 7, TOY_SCRIPT).to_jsonl()
    other = generate(toy_day(), 8, TOY_SCRIPT).to_jsonl()

    assert first == again
    assert first != other


def test_every_line_is_a_tracker_body_and_every_event_is_a_phone_event():
    replay = generate(toy_day(), 3, TOY_SCRIPT)
    zone = ZoneInfo("Europe/Moscow")

    for line in replay.to_jsonl().splitlines():
        raw = json.loads(line)
        if "command" in raw:
            assert raw == {"command": FIRE_PRESET, "args": {"index": 0}, "at_s": at(10, 25)}
            continue
        Track.model_validate(raw)
        for event in raw.get("events", ()):
            EVENT.validate_python(event)
        for point in raw["points"]:
            assert local_time(point["time"], zone) is not None


def test_one_engineer_gets_stuck_in_traffic_for_twenty_five_minutes_on_one_leg():
    calm = generate(toy_day(), 4, ())
    late = generate(toy_day(), 4, (Incident(TRAFFIC, engineer=0, visit=0),))

    assert event_at(late, "e1", "o1", ARRIVED) == event_at(calm, "e1", "o1", ARRIVED) + 25 * 60
    assert event_at(late, "e1", "o1", STARTED) == event_at(late, "e1", "o1", ARRIVED)


def test_one_engineer_finishes_a_job_twenty_minutes_early():
    calm = generate(toy_day(), 5, ())
    early = generate(toy_day(), 5, (Incident(EARLY_FINISH, engineer=0, visit=0),))

    assert event_at(early, "e1", "o1", FINISHED) == event_at(calm, "e1", "o1", FINISHED) - 20 * 60
    assert event_at(early, "e1", "o1", STARTED) == at(9, 20)


def test_a_missing_customer_interrupts_the_visit_and_leaves_it_unfinished():
    replay = generate(toy_day(), 6, (Incident(NOT_HOME, engineer=0, visit=0, wait_min=10),))

    assert events(replay, "e1", "o1") == [
        ("o1", DEPARTED, at(9)),
        ("o1", ARRIVED, at(9, 20)),
        ("o1", INTERRUPTED, at(9, 30)),
    ]


def test_a_customer_who_refuses_ends_the_visit_without_work():
    replay = generate(toy_day(), 6, (Incident(REFUSE, engineer=0, visit=0, wait_min=2),))

    assert events(replay, "e1", "o1") == [
        ("o1", DEPARTED, at(9)),
        ("o1", ARRIVED, at(9, 20)),
        ("o1", INTERRUPTED, at(9, 22)),
    ]


def test_a_forgotten_arrival_has_no_arrived_fact_but_the_gps_stops_at_the_address():
    replay = generate(toy_day(), 7, (Incident(FORGOT_ARRIVED, engineer=1, visit=0),))

    assert [status for _, status, _ in events(replay, "e2", "o3")] == [DEPARTED, STARTED, FINISHED]
    started = next(point for _, second, point in replay.points("e2") if second == at(10))
    assert distance_m(started, spot(3, 0)) < 50


def test_a_signal_gap_removes_six_minutes_of_marks_but_keeps_the_statuses():
    replay = generate(toy_day(), 8, (Incident(SIGNAL_GAP, engineer=0, visit=0),))
    seconds = {second for _, second, _ in replay.points("e1")}

    assert not {second for second in seconds if at(9, 7) <= second < at(9, 13)}
    assert at(9, 6, 30) in seconds and at(9, 13) in seconds
    assert {status for _, status, _ in events(replay, "e1", "o1")} == {DEPARTED, ARRIVED, STARTED, FINISHED}


def field_runtime(tmp_path: Path, monkeypatch, day: Day = DAY, clock=lambda: CLOCK) -> Runtime:
    for plugin in TOYS:
        monkeypatch.setitem(sys.modules, plugin.__name__, plugin)
    config = tmp_path / "deployer.json"
    config.write_text(
        json.dumps(
            {
                "plugins": list(FIELD_PLUGINS),
                "required": [],
                "settings": {"engineer-link": {"secret": SECRET, "link_base": BASE}},
            }
        ),
        encoding="utf-8",
    )
    deployer = loader.deployer_layer(config)
    registry = cache(lambda chosen: loader.load(chosen, deployer, DATA, tmp_path / "cache"))
    store = open_store(tmp_path / "store", registry(FIELD_PLUGINS).record_types())
    store.apply(day.id, DISPATCHER, "kernel.import", [Put(day), *map(Put, ENGINEERS), *map(Put, ORDERS)], clock())
    return Runtime(store=store, registry=registry, deployer=deployer, clock=clock)


ABSENT = (Incident(NOT_HOME, engineer=0, visit=0, wait_min=10),)


def toy_replay(client, tmp_path: Path, incidents=ABSENT):
    plan = client.post("/api/queries/kernel.plan", json={"day_id": DAY.id})
    paths = client.post("/api/queries/kernel.paths", json={"day_id": DAY.id})
    replay = generate(read_day(plan.json(), paths.json()), 11, incidents)
    replay_path = tmp_path / "replay.jsonl"
    replay_path.write_text(replay.to_jsonl(), encoding="utf-8")
    return replay, replay_path


def kernel_app(runtime: Runtime) -> FastAPI:
    app = FastAPI()
    app.include_router(http.router(runtime, commands.operations(runtime)))
    return app


def test_a_short_replay_reaches_the_day_view_through_the_real_http_intake(tmp_path, monkeypatch):
    runtime = field_runtime(tmp_path, monkeypatch)
    selected_plan(runtime)
    with TestClient(kernel_app(runtime), base_url=BASE) as client:
        replay, replay_path = toy_replay(client, tmp_path)

        played = play(client, DAY.id, replay_path, speed=0)
        shown = client.post("/api/queries/kernel.day", json={"day_id": DAY.id}).json()
        presence = client.post("/api/queries/engineer-link.presence", json={"day_id": DAY.id}).json()
        try:
            play(client, DAY.id, replay_path, speed=0)
        except ValueError as error:
            again = str(error)

    assert played.engineers == 2
    assert "нужен чистый день" in again
    assert not any(item["linked"] for item in presence)
    assert "o1" in shown["pool"]
    assert [visit["order_id"] for visit in shown["engineers"]["e1"]["state"]["done"]] == ["o3"]
    actual = {visit["order_id"]: visit for visit in shown["actual"]["e1"]["visits"]}
    assert actual["o1"]["frozen"] is False
    assert actual["o1"]["depart"] * 60 == event_at(replay, "e1", "o1", DEPARTED)
    assert actual["o1"]["arrive"] * 60 == event_at(replay, "e1", "o1", ARRIVED)
    assert actual["o3"]["start"] * 60 == event_at(replay, "e1", "o3", STARTED)
    assert actual["o3"]["finish"] * 60 == event_at(replay, "e1", "o3", FINISHED)
    last = replay.points("e1")[-1][2]
    position = shown["engineers"]["e1"]["state"]["position"]
    assert distance_m((position["lat"], position["lon"]), last) < 30


def test_a_replay_plays_on_an_unpinned_server_clock_when_the_day_is_today(tmp_path, monkeypatch):
    moscow = timezone(timedelta(hours=3))
    today = Day(id=DAY.id, date=datetime.now(moscow).date().isoformat())
    runtime = field_runtime(tmp_path, monkeypatch, today, lambda: datetime.now(moscow).isoformat())
    clock_morning(runtime)
    selected_plan(runtime)
    with TestClient(kernel_app(runtime), base_url=BASE) as client:
        replay, replay_path = toy_replay(client, tmp_path)

        played = play(client, DAY.id, replay_path, speed=0)
        shown = client.post("/api/queries/kernel.day", json={"day_id": DAY.id}).json()

    assert replay.date == today.date
    assert played.points == len(replay.points())
    assert "o1" in shown["pool"]


def clock_morning(runtime: Runtime) -> None:
    store = runtime.store
    store.apply(DAY.id, DISPATCHER, "kernel.clock", [Put(store_day(runtime, clock_s=at(8)))], runtime.clock())


def store_day(runtime: Runtime, **fields) -> Day:
    found = runtime.store.records(DAY.id).get(Day, DAY.id)
    return replace(found, fields={**found.fields, **fields})


def test_a_day_of_another_date_is_refused_before_any_link_is_issued():
    tape = read_replay_text(generate(toy_day(), 1, ()).to_jsonl())
    plan = plan_json(date="2026-10-19")
    sunday = "Sun, 18 Oct 2026 21:30:00 GMT"
    monday = "Mon, 19 Oct 2026 06:00:00 GMT"

    later = read_replay_text(retimed(tape_text(), "2026-10-18"))

    check_ready(plan, {"actual": {}}, tape, monday)
    with pytest.raises(ValueError, match="на сервере 2026-10-19"):
        check_ready(plan_json(date="2026-10-18"), {"actual": {}}, later, sunday)
    with pytest.raises(ValueError, match="повтор собран на 2026-10-19, а день на 2026-10-20"):
        check_ready(plan_json(date="2026-10-20"), {"actual": {}}, tape, None)


def test_a_simulated_plan_and_a_used_day_are_refused():
    tape = read_replay_text(generate(toy_day(), 1, ()).to_jsonl())
    simulated = plan_json(plugins=["field-sim"], settings={"field-sim": {"enabled": True}})

    check_ready(plan_json(plugins=["field-sim"], settings={"field-sim": {"enabled": False}}), {"actual": {}}, tape, None)
    with pytest.raises(ValueError, match="field-sim"):
        check_ready(simulated, {"actual": {}}, tape, None)
    with pytest.raises(ValueError, match="часы дня уже на 09:30"):
        check_clean(plan_json(clock_s=at(9, 30)), {"actual": {}}, at(9))
    with pytest.raises(ValueError, match=r"факты с поля \(e1\)"):
        check_clean(plan_json(), {"actual": {"e1": {}}}, at(9))
    check_clean(plan_json(clock_s=at(8)), {"actual": {}}, at(9))


def test_statuses_of_one_second_keep_the_visit_order():
    tight = EngineerDay(
        "e1",
        (
            stop("o1", spot(1, 0), "09:00", "09:20", "09:20", "09:50"),
            stop("o2", spot(2, 0), "09:50", "10:10", "10:10", "10:40"),
        ),
        ((BASE_POINT, spot(1, 0)), (spot(1, 0), spot(2, 0))),
    )
    replay = generate(DayReplay("2026-10-19", "Europe/Moscow", (tight,)), 1, ())

    same = [(order_id, status) for order_id, status, second in events(replay) if second == at(9, 50)]
    assert same == [("o1", FINISHED), ("o2", DEPARTED)]


def test_default_incidents_take_a_free_engineer_with_a_fitting_visit_and_fail_when_none_is_left():
    walk = EngineerDay("w", (stop("a", spot(1, 0), "09:00", "09:01", "09:01", "09:31"),), ((BASE_POINT, spot(1, 0)),))
    drive = toy_day().engineers

    placed = place_incidents((walk, *drive), (Incident(TRAFFIC), Incident(EARLY_FINISH), Incident(REFUSE)))

    assert {engineer_id: [(item.kind, visit) for item, visit in found] for engineer_id, found in placed.items()} == {
        "e1": [(TRAFFIC, 0)],
        "w": [(EARLY_FINISH, 0)],
        "e2": [(REFUSE, 0)],
    }
    with pytest.raises(ValueError, match="signal-gap не хватило инженера"):
        place_incidents(drive, (Incident(NOT_HOME), Incident(REFUSE), Incident(SIGNAL_GAP)))
    with pytest.raises(ValueError, match="уже занят"):
        place_incidents(drive, (Incident(NOT_HOME, engineer=0, visit=0), Incident(REFUSE, engineer=0, visit=0)))


def test_traffic_is_a_standstill_and_marks_go_on_after_the_last_finish():
    replay = generate(toy_day(), 2, (Incident(TRAFFIC, engineer=0, visit=0),))
    marks = {second: point for _, second, point in replay.points("e1")}
    stalled = [marks[second] for second in range(at(9, 10), at(9, 35), 30)]

    assert max(distance_m(stalled[0], point) for point in stalled) < 40
    assert max(marks) == at(11, 15)
    assert distance_m(marks[max(marks)], spot(2, 0)) < 20


def test_an_estimated_straight_leg_wanders_sideways():
    straight = toy_day().engineers[0]
    wandering = EngineerDay(straight.engineer_id, straight.stops, straight.legs, (True, True))
    day = DayReplay("2026-10-19", "Europe/Moscow", (wandering,))
    points = {second: point for _, second, point in generate(day, 3, ()).points("e1")}
    line = spot(0, 0), spot(1, 0)

    assert max(abs(points[second][1] - line[0][1]) * 63_000 for second in range(at(9), at(9, 20), 30)) > 50


@pytest.fixture(scope="module")
def demo_day() -> DayReplay:
    from planner.api.app import app

    from tests.kernel.runtime.test_deployed_demo import plan_of

    planned = plan_of("replay-demo")
    client = TestClient(app, headers={"X-Session": "replay-demo"})
    body = {"day_id": planned["day"]["id"], "plan_id": planned["plan"]["id"]}
    return read_day(planned, client.post("/api/queries/kernel.paths", json=body).json())


def test_the_default_script_shows_every_incident_on_a_real_demo_plan(demo_day):
    script = default_incidents()
    replay = generate(demo_day, 1, script)
    placed = {item.kind: (engineer_id, visit) for engineer_id, found in place_incidents(demo_day.engineers, script).items() for item, visit in found}
    stops = {engineer.engineer_id: engineer.stops for engineer in demo_day.engineers}

    def planned(kind):
        engineer_id, visit = placed[kind]
        return engineer_id, stops[engineer_id][visit]

    assert len({engineer_id for engineer_id, _ in placed.values()}) == len(placed) == len(KINDS) - 1
    who, late = planned(TRAFFIC)
    assert event_at(replay, who, late.order_id, ARRIVED) == late.arrive_s + 25 * 60
    who, early = planned(EARLY_FINISH)
    assert event_at(replay, who, early.order_id, FINISHED) == early.finish_s - 20 * 60
    who, absent = planned(NOT_HOME)
    assert event_at(replay, who, absent.order_id, INTERRUPTED) == absent.arrive_s + 10 * 60
    who, refused = planned(REFUSE)
    assert event_at(replay, who, refused.order_id, INTERRUPTED) == refused.arrive_s + 2 * 60
    who, forgot = planned(FORGOT_ARRIVED)
    assert [status for _, status, _ in events(replay, who, forgot.order_id)] == [DEPARTED, STARTED, FINISHED]
    who, silent = planned(SIGNAL_GAP)
    seconds = {second for _, second, _ in replay.points(who)}
    assert any(not seconds & set(range(start, start + 6 * 60, 30)) for start in range(silent.depart_s, silent.arrive_s, 30))
    assert [command.name for command in replay.commands] == [FIRE_PRESET]


SECRET_TOKENS = ("tok-e1-very-secret", "tok-e2-very-secret")


class FakeServer:
    """Сервер базы в памяти: ссылки с токенами, приём трекера, команды; tracker_fail ломает приём с n-го запроса."""

    def __init__(self, tracker_fail: int | None = None, flaky: int = 0) -> None:
        self.commands: list[tuple[str, dict]] = []
        self.tracker = 0
        self.tracker_fail = tracker_fail
        self.flaky = flaky

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/queries/kernel.plan":
            return httpx.Response(200, json=plan_json())
        if path == "/api/queries/kernel.day":
            return httpx.Response(200, json={"actual": {}})
        if path == "/api/intake/field-http.tracker":
            self.tracker += 1
            if self.flaky:
                self.flaky -= 1
                return httpx.Response(503)
            if self.tracker_fail is not None and self.tracker >= self.tracker_fail:
                return httpx.Response(422, json={"detail": {"reasons": [{"key": "field-http.bad-batch"}]}})
            sent = len(json.loads(request.content)["points"])
            return httpx.Response(200, json={"seq": 1, "day_id": DAY.id, "result": {"accepted": sent, "outside": 0}})
        body = json.loads(request.content)
        self.commands.append((body["name"], body.get("args") or {}))
        if body["name"] == "engineer-link.issue":
            token = SECRET_TOKENS[body["args"]["engineer_id"] == "e2"]
            return httpx.Response(200, json={"seq": 1, "result": {"url": f"{BASE}/?page=x#token={token}"}})
        return httpx.Response(200, json={"seq": 1, "day_id": DAY.id, "result": {}})

    def revoked(self) -> list[str]:
        return [args["engineer_id"] for name, args in self.commands if name == REVOKE]


def plan_json(date: str = "2026-10-19", plugins=(), settings=None, clock_s: int | None = None) -> dict:
    fields = {"timezone": "Europe/Moscow"} | ({} if clock_s is None else {"clock_s": clock_s})
    params = {"plugins": list(plugins), "settings": settings or {}}
    return {"day": {"id": DAY.id, "date": date, "fields": fields}, "plan": {"id": "p1", "params": params}}


def tape_text() -> str:
    return generate(toy_day(), 1, ()).to_jsonl()


def retimed(text: str, date: str) -> str:
    return text.replace("2026-10-19T", f"{date}T")


def read_replay_text(text: str):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "tape.jsonl"
        path.write_text(text, encoding="utf-8")
        return read_replay(path, "Europe/Moscow")


def fake_client(server: FakeServer) -> httpx.Client:
    return httpx.Client(base_url=BASE, transport=httpx.MockTransport(server))


def test_links_are_revoked_after_a_normal_run_and_after_a_failure(tmp_path):
    replay_path = tmp_path / "replay.jsonl"
    replay_path.write_text(tape_text(), encoding="utf-8")
    calm, broken = FakeServer(), FakeServer(tracker_fail=3)

    played = play(fake_client(calm), DAY.id, replay_path, speed=0)
    with pytest.raises(ValueError, match="bad-batch"):
        play(fake_client(broken), DAY.id, replay_path, speed=0)

    assert played.engineers == 2 and calm.revoked() == ["e1", "e2"]
    assert broken.revoked() == ["e1", "e2"]
    assert [name for name, _ in calm.commands][:2] == ["engineer-link.issue"] * 2


def test_a_server_error_is_retried_once(tmp_path):
    replay_path = tmp_path / "replay.jsonl"
    replay_path.write_text(tape_text(), encoding="utf-8")
    once, twice = FakeServer(flaky=1), FakeServer(flaky=2)

    play(fake_client(once), DAY.id, replay_path, speed=0)
    with pytest.raises(ValueError, match="HTTP 503"):
        play(fake_client(twice), DAY.id, replay_path, speed=0)

    assert once.flaky == 0 and twice.revoked() == ["e1", "e2"]


def test_ticks_follow_the_monotonic_clock_and_lateness_does_not_add_up(tmp_path):
    replay_path = tmp_path / "replay.jsonl"
    replay_path.write_text(tape_text(), encoding="utf-8")
    now = [0.0]
    slept: list[float] = []

    def sleep(seconds):
        slept.append(seconds)
        now[0] += seconds + 0.3

    played = play(fake_client(FakeServer(flaky=1)), DAY.id, replay_path, speed=60, sleep=sleep, batch_s=60, monotonic=lambda: now[0])

    assert played.late_s == pytest.approx(0.3)
    assert all(seconds == pytest.approx(0.7) for seconds in slept[1:])


def load_tool(name: str):
    path = Path(__file__).parents[2] / "tools" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"replay_tool_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_player_never_prints_tokens_and_reports_a_dead_server(tmp_path, monkeypatch, capsys):
    tool = load_tool("play_replay")
    replay_path = tmp_path / "replay.jsonl"
    replay_path.write_text(tape_text(), encoding="utf-8")
    servers = iter((FakeServer(), FakeServer(tracker_fail=2)))
    fake = SimpleNamespace(Client=lambda **_: nullcontext(fake_client(next(servers))), HTTPError=httpx.HTTPError)
    monkeypatch.setattr(tool, "httpx", fake)

    done = tool.main([BASE, "--day", DAY.id, "--replay", str(replay_path), "--speed", "0"])
    failed = tool.main([BASE, "--day", DAY.id, "--replay", str(replay_path), "--speed", "0"])
    monkeypatch.setattr(tool, "httpx", httpx)
    dead = tool.main(["http://127.0.0.1:9", "--day", DAY.id, "--replay", str(replay_path), "--speed", "0"])
    printed = capsys.readouterr()

    assert (done, failed, dead) == (0, 1, 1)
    assert "повтор не проигран" in printed.err and "Traceback" not in printed.err
    assert not any(token in printed.out + printed.err for token in SECRET_TOKENS)
