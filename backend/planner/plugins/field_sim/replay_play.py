"""Проигрыватель повтора: привязки инженеров, трекерные пакеты, статусы и часы дня через HTTP API базы."""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from planner.plugins.field_sim.replay_gen import check_clean

SESSION = "replay"
TRACKER = "/api/intake/field-http.tracker"
COMMAND = "/api/commands"
CLOCK = "kernel.clock"
PUSH = "field-http.push"
LINK = "engineer-link.issue"
REVOKE = "engineer-link.revoke"
QUERY_DAY = "kernel.day"
QUERY_PLAN = "kernel.plan"
FIELD_SIM = "field-sim"
DEFAULT_ZONE = "Europe/Moscow"
SERVER_ZONE = ZoneInfo("Europe/Moscow")
DAY_S = 24 * 3600
BATCH_S = 120
TIMEOUT_S = 10.0


@dataclass(frozen=True)
class Batch:
    """Пакет повтора: устройство, отметки и события, последняя секунда пакета."""

    at_s: int
    device: str
    points: tuple[dict[str, Any], ...]
    events: tuple[dict[str, Any], ...]
    number: int


@dataclass(frozen=True)
class Order:
    """Команда диспетчера из повтора в секунду дня."""

    at_s: int
    name: str
    args: dict[str, Any]
    number: int


@dataclass(frozen=True)
class Tape:
    """Файл повтора: дата отметок, пакеты по времени и команды диспетчера."""

    date: str | None
    batches: tuple[Batch, ...]
    orders: tuple[Order, ...]

    @property
    def start_s(self) -> int:
        """Первая секунда повтора."""
        return min(item.at_s for item in (*self.batches, *self.orders))

    @property
    def devices(self) -> tuple[str, ...]:
        """Инженеры, чьи пакеты есть в файле."""
        return tuple(sorted({batch.device for batch in self.batches}))


@dataclass(frozen=True)
class Played:
    """Итог проигрывания: пакеты, отметки, статусы, инженеры, команды, запросы и наибольшее опоздание тика."""

    batches: int
    points: int
    events: int
    engineers: int
    commands: int = 0
    requests: int = 0
    late_s: float = 0.0
    wall_s: float = 0.0


def read_replay(path: Path, zone: str) -> Tape:
    """Пакеты и команды JSONL проверяются до отправки; отметки разных дат это ValueError."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise ValueError(f"файл повтора не прочитан: {error.strerror}") from error
    batches = []
    orders = []
    dates = set()
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
            if isinstance(raw, Mapping) and "command" in raw:
                orders.append(_order(raw, number))
                continue
            device, points, events = _line(raw)
            moments = [_moment(point.get("time"), ZoneInfo(zone)) for point in points]
        except (TypeError, ValueError) as error:
            raise ValueError(f"строка {number} не прочитана: {error}") from error
        dates |= {moment.date().isoformat() for moment in moments}
        seconds = [moment.hour * 3600 + moment.minute * 60 + moment.second for moment in moments]
        seconds += [int(event["at_s"]) for event in events]
        if seconds:
            batches.append(Batch(max(seconds), device, points, events, number))
    if len(dates) > 1:
        raise ValueError(f"в файле повтора отметки разных дат: {', '.join(sorted(dates))}")
    if not batches:
        raise ValueError("в файле повтора нет пакетов")
    ordered = tuple(sorted(batches, key=lambda batch: (batch.at_s, batch.number)))
    return Tape(next(iter(dates), None), ordered, tuple(sorted(orders, key=lambda order: (order.at_s, order.number))))


def play(
    client: httpx.Client,
    day_id: str,
    replay: Path,
    speed: float = 60.0,
    session: str = SESSION,
    run_id: str | None = None,
    sleep: Callable[[float], None] = time.sleep,
    batch_s: int = BATCH_S,
    monotonic: Callable[[], float] = time.monotonic,
) -> Played:
    """Проверка дня, ссылки инженеров файла, тики часов по batch_s секунд дня; ссылки снимаются при любом исходе."""
    planned = _post(client, f"/api/queries/{QUERY_PLAN}", json={"day_id": day_id})
    _ok(planned, QUERY_PLAN)
    plan = planned.json()
    tape = read_replay(replay, day_zone(plan))
    today = _post(client, f"/api/queries/{QUERY_DAY}", json={"day_id": day_id, "at_s": DAY_S - 1})
    _ok(today, QUERY_DAY)
    check_ready(plan, today.json(), tape, planned.headers.get("date"))
    run = run_id or uuid.uuid4().hex
    tokens: dict[str, str] = {}
    try:
        for engineer_id in tape.devices:
            tokens[engineer_id] = issue_token(client, day_id, engineer_id, session, run)
        played = _stream(client, day_id, tape, tokens, speed, session, run, batch_s, sleep, monotonic)
    except BaseException as error:
        failed = revoke_tokens(client, day_id, tokens, session, run)
        if failed:
            error.add_note(f"привязки не сняты: {', '.join(failed)}")
        raise
    failed = revoke_tokens(client, day_id, tokens, session, run)
    if failed:
        raise ValueError(f"повтор проигран, но привязки не сняты: {', '.join(failed)}")
    return played


def check_ready(plan: Mapping, today: Mapping, tape: Tape, server_header: str | None) -> None:
    """Выбранный план без field-sim, даты файла, дня и сервера совпадают, день чистый; иначе ValueError."""
    selected = plan.get("plan")
    if not isinstance(selected, Mapping):
        raise ValueError("у дня нет выбранного плана")
    params = selected.get("params") or {}
    simulated = ((params.get("settings") or {}).get(FIELD_SIM) or {}).get("enabled")
    if FIELD_SIM in (params.get("plugins") or ()) and simulated:
        raise ValueError("в выбранном плане включён источник field-sim: его факты смешаются с повтором, выключите его")
    day_date = str((plan.get("day") or {}).get("date", ""))
    if tape.date is not None and tape.date != day_date:
        raise ValueError(f"повтор собран на {tape.date}, а день на {day_date}")
    server_date = _server_date(server_header)
    if server_date is not None and server_date != day_date:
        raise ValueError(
            f"на сервере {server_date}, а день на {day_date}: приём трекера пишет в день сегодняшней даты сервера"
        )
    check_clean(plan, today, tape.start_s)


def day_zone(plan: Mapping) -> str:
    """Часовой пояс дня по ответу kernel.plan; без пояса Europe/Moscow."""
    fields = (plan.get("day") or {}).get("fields") or {}
    zone = str(fields.get("timezone", DEFAULT_ZONE))
    try:
        ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise ValueError(f"неизвестный часовой пояс дня {zone}") from error
    return zone


def issue_token(client: httpx.Client, day_id: str, engineer_id: str, session: str, run: str) -> str:
    """Новая привязка инженера; токен только в памяти и нигде не печатается."""
    answer = _post(
        client,
        COMMAND,
        json={
            "name": LINK,
            "day_id": day_id,
            "request_id": f"replay-link:{run}:{engineer_id}",
            "args": {"engineer_id": engineer_id},
        },
        headers=_session(session),
    )
    _ok(answer, LINK)
    url = str((answer.json().get("result") or {}).get("url", ""))
    if "#token=" not in url:
        raise ValueError(f"ссылка инженера {engineer_id} без токена")
    return url.split("#token=", 1)[1]


def revoke_tokens(client: httpx.Client, day_id: str, tokens: dict[str, str], session: str, run: str) -> list[str]:
    """Снимает выданные привязки и забывает токены; возвращает инженеров, чью привязку снять не удалось."""
    failed = []
    for engineer_id in list(tokens):
        try:
            answer = _post(
                client,
                COMMAND,
                json={
                    "name": REVOKE,
                    "day_id": day_id,
                    "request_id": f"replay-revoke:{run}:{engineer_id}",
                    "args": {"engineer_id": engineer_id},
                },
                headers=_session(session),
            )
            _ok(answer, REVOKE)
        except (httpx.HTTPError, ValueError):
            failed.append(engineer_id)
    tokens.clear()
    return failed


def clock(client: httpx.Client, day_id: str, at_s: int, session: str, run: str) -> None:
    """Секунда дня командой kernel.clock; отказ назад это ValueError с причиной."""
    answer = _post(
        client,
        COMMAND,
        json={"name": CLOCK, "day_id": day_id, "request_id": f"replay-clock:{run}:{at_s}", "args": {"at_s": at_s}},
        headers=_session(session),
    )
    _ok(answer, CLOCK)


def _stream(
    client: httpx.Client,
    day_id: str,
    tape: Tape,
    tokens: Mapping[str, str],
    speed: float,
    session: str,
    run: str,
    batch_s: int,
    sleep: Callable[[float], None],
    monotonic: Callable[[], float],
) -> Played:
    start = tape.start_s
    began = monotonic()
    late = 0.0
    points = events = requests = 0
    for tick_s, batches, orders in _ticks(tape, batch_s):
        if speed > 0:
            target = began + (tick_s - start) / speed
            wait = target - monotonic()
            if wait > 0:
                sleep(wait)
            late = max(late, monotonic() - target)
        clock(client, day_id, tick_s, session, run)
        requests += 1
        for device, marks, statuses in _by_device(batches):
            if marks:
                points += _tracker(client, day_id, device, marks, tokens)
                requests += 1
            if statuses:
                events += _phone(client, day_id, device, statuses, tokens, run, tick_s)
                requests += 1
        for order in orders:
            _dispatch(client, day_id, order, session, run)
            requests += 1
    return Played(
        len(tape.batches), points, events, len(tokens), len(tape.orders), requests, late, monotonic() - began
    )


def _ticks(tape: Tape, batch_s: int) -> list[tuple[int, list[Batch], list[Order]]]:
    """Тики часов через batch_s секунд дня от первой секунды; в тике всё, что было после прошлого тика."""
    start = tape.start_s
    found: dict[int, tuple[list[Batch], list[Order]]] = {}
    for kind, items in ((0, tape.batches), (1, tape.orders)):
        for item in items:
            tick = min(start - (start - item.at_s) // batch_s * batch_s, DAY_S - 1)
            found.setdefault(tick, ([], []))[kind].append(item)
    for at_s in range(start, max(found) + 1, batch_s):
        found.setdefault(at_s, ([], []))
    return [(tick, *found[tick]) for tick in sorted(found)]


def _by_device(batches: Sequence[Batch]) -> list[tuple[str, list[dict[str, Any]], list[dict[str, Any]]]]:
    found: dict[str, tuple[list[dict[str, Any]], list[dict[str, Any]]]] = {}
    for batch in batches:
        marks, statuses = found.setdefault(batch.device, ([], []))
        marks += batch.points
        statuses += batch.events
    return [(device, marks, statuses) for device, (marks, statuses) in found.items()]


def _tracker(
    client: httpx.Client, day_id: str, device: str, marks: list[dict[str, Any]], tokens: Mapping[str, str]
) -> int:
    body = json.dumps({"device": device, "points": marks}, ensure_ascii=False, separators=(",", ":")).encode()
    headers = {**_bearer(tokens, device), "content-type": "application/json"}
    answer = _post(client, TRACKER, content=body, headers=headers)
    _ok(answer, TRACKER)
    reply = answer.json()
    if reply.get("day_id") != day_id:
        raise ValueError(
            f"отметки трекера записаны в день {reply.get('day_id')}, а не в {day_id}:"
            " приём трекера пишет в день сегодняшней даты сервера"
        )
    outside = int((reply.get("result") or {}).get("outside", 0))
    if outside:
        raise ValueError(f"{outside} отметок трекера не попали в дату дня {day_id}")
    return len(marks)


def _phone(
    client: httpx.Client,
    day_id: str,
    device: str,
    statuses: list[dict[str, Any]],
    tokens: Mapping[str, str],
    run: str,
    tick_s: int,
) -> int:
    answer = _post(
        client,
        COMMAND,
        json={
            "name": PUSH,
            "day_id": day_id,
            "request_id": f"replay-event:{run}:{device}:{tick_s}",
            "args": {"events": statuses},
        },
        headers=_bearer(tokens, device),
    )
    _ok(answer, PUSH)
    return len(statuses)


def _dispatch(client: httpx.Client, day_id: str, order: Order, session: str, run: str) -> None:
    answer = _post(
        client,
        COMMAND,
        json={
            "name": order.name,
            "day_id": day_id,
            "request_id": f"replay-command:{run}:{order.number}",
            "args": order.args,
        },
        headers=_session(session),
    )
    _ok(answer, order.name)


def _order(raw: Mapping[str, Any], number: int) -> Order:
    name, args, at_s = raw.get("command"), raw.get("args") or {}, raw.get("at_s")
    if not isinstance(name, str) or not isinstance(args, Mapping) or type(at_s) is not int:
        raise ValueError("команда без имени, args или at_s")
    return Order(at_s, name, dict(args), number)


def _server_date(header: str | None) -> str | None:
    if not header:
        return None
    try:
        return parsedate_to_datetime(header).astimezone(SERVER_ZONE).date().isoformat()
    except (TypeError, ValueError):
        return None


def _post(client: httpx.Client, url: str, **sent: Any) -> httpx.Response:
    answer = client.post(url, **sent)
    return client.post(url, **sent) if answer.status_code >= 500 else answer


def _line(raw: Any) -> tuple[str, tuple[dict[str, Any], ...], tuple[dict[str, Any], ...]]:
    if not isinstance(raw, Mapping):
        raise ValueError("строка не объект")
    device = raw.get("device")
    points = raw.get("points")
    events = raw.get("events") or []
    if not isinstance(device, str) or not device:
        raise ValueError("нет устройства")
    if not isinstance(points, list) or not isinstance(events, list):
        raise ValueError("points и events должны быть списками")
    for point in points:
        if not isinstance(point, Mapping) or not {"time", "lat", "lon"} <= set(point):
            raise ValueError("отметка без time, lat или lon")
    for event in events:
        if not isinstance(event, Mapping) or "at_s" not in event:
            raise ValueError("событие без at_s")
    return device, tuple(dict(point) for point in points), tuple(dict(event) for event in events)


def _moment(value: Any, zone: ZoneInfo) -> datetime:
    try:
        moment = (
            datetime.fromtimestamp(value, zone)
            if isinstance(value, (int, float))
            else datetime.fromisoformat(str(value))
        )
    except (OverflowError, OSError, ValueError) as error:
        raise ValueError(f"время отметки {value} не прочитано") from error
    return moment.replace(tzinfo=zone) if moment.tzinfo is None else moment.astimezone(zone)


def _session(name: str) -> dict[str, str]:
    return {"X-Session": name}


def _bearer(tokens: Mapping[str, str], engineer_id: str) -> dict[str, str]:
    token = tokens.get(engineer_id)
    if token is None:
        raise ValueError(f"нет привязки инженера {engineer_id}")
    return {"Authorization": f"Bearer {token}"}


def _ok(answer: httpx.Response, name: str) -> None:
    if answer.status_code == 200:
        return
    reason = _reason(answer)
    raise ValueError(f"{name}: HTTP {answer.status_code}{reason}")


def _reason(answer: httpx.Response) -> str:
    try:
        detail = answer.json().get("detail")
    except ValueError:
        return ""
    if isinstance(detail, Mapping):
        reasons = detail.get("reasons")
        if isinstance(reasons, list):
            return " " + ", ".join(_key(item) for item in reasons)
        return f" {detail.get('key', '')}"
    if isinstance(detail, list):
        return " " + ", ".join(_key(item) for item in detail)
    return f" {detail}" if detail else ""


def _key(item: Any) -> str:
    return str(item.get("key", item)) if isinstance(item, Mapping) else str(item)
