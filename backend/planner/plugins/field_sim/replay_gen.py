"""Генератор повтора дня: трекерные пакеты из плана, шум GPS, остановки и встроенные происшествия."""

from __future__ import annotations

import json
import math
import random
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date as Date
from datetime import datetime, timedelta
from datetime import time as Time
from functools import cached_property
from typing import Any
from zoneinfo import ZoneInfo

from planner.plugins.field_sim.simulator import haversine_km, point_along

Coords = tuple[float, float]
METERS_PER_DEGREE = 111_320.0
NOISE_M = 8.0
WAIT_NOISE_M = 3.0
WANDER_M = 120.0
WANDER_WAVES = 2
STEP_S = 30
SPEED_SWING = 0.15
TAU = 2.0 * math.pi
DAY_S = 24 * 3600
NOT_HOME_WAIT_MIN = 10
REFUSE_WAIT_MIN = 2
GAP_S = 6 * 60
IDLE_TAIL_S = 10 * 60
TRAFFIC = "traffic"
EARLY_FINISH = "early-finish"
NOT_HOME = "not-home"
REFUSE = "refuse"
FORGOT_ARRIVED = "forgot-arrived"
SIGNAL_GAP = "signal-gap"
NEW_ORDER = "new-order"
KINDS = (TRAFFIC, EARLY_FINISH, NOT_HOME, REFUSE, FORGOT_ARRIVED, SIGNAL_GAP, NEW_ORDER)
FIRE_PRESET = "data-beeline.fire-preset"
DEPARTED = "departed"
ARRIVED = "arrived"
STARTED = "started"
FINISHED = "finished"
INTERRUPTED = "interrupted"
STATUS_ORDER = {status: index for index, status in enumerate((DEPARTED, ARRIVED, STARTED, FINISHED, INTERRUPTED))}


@dataclass(frozen=True)
class Stop:
    """Плановый визит с точкой адреса и минутами дня в секундах."""

    order_id: str
    point: Coords
    depart_s: int
    arrive_s: int
    start_s: int
    finish_s: int


@dataclass(frozen=True)
class EngineerDay:
    """Инженер повтора: визиты по порядку и ломаные от начала до каждого адреса."""

    engineer_id: str
    stops: tuple[Stop, ...]
    legs: tuple[tuple[Coords, ...], ...]
    estimated: tuple[bool, ...] = ()
    shift_end_s: int | None = None

    @cached_property
    def marks(self) -> tuple[tuple[float, ...], ...]:
        """Пройденные километры у точек каждой ломаной."""
        found = []
        for leg in self.legs:
            total = 0.0
            walked = [0.0]
            for a, b in zip(leg, leg[1:]):
                total += haversine_km(*a, *b)
                walked.append(total)
            found.append(tuple(walked))
        return tuple(found)


@dataclass(frozen=True)
class DayReplay:
    """День для повтора: дата и часовой пояс для времени отметок, инженеры по id."""

    date: str
    zone: str
    engineers: tuple[EngineerDay, ...]


@dataclass(frozen=True)
class Incident:
    """Происшествие сценария: вид, инженер и визит по номеру, если заданы, параметры; у новой заявки заготовка и минута."""

    kind: str
    engineer: int | None = None
    visit: int | None = None
    minutes: int | None = None
    wait_min: int | None = None
    gap_s: int | None = None
    preset: int = 0
    at_min: int | None = None


@dataclass(frozen=True)
class Status:
    """Статус визита с номером визита в маршруте в секунду дня."""

    order_id: str
    status: str
    at_s: int
    visit: int = 0


@dataclass(frozen=True)
class Command:
    """Команда диспетчера в секунду дня, например новая заявка заготовкой дня."""

    at_s: int
    name: str
    args: Mapping[str, Any]


@dataclass(frozen=True)
class Line:
    """Пакет трекера одного инженера: отметки и статусы, попавшие на его секунду."""

    at_s: int
    engineer_id: str
    points: tuple[Coords, ...] = ()
    events: tuple[Status, ...] = ()


@dataclass(frozen=True)
class Replay:
    """Готовый повтор: строки JSONL по времени и минутный день для их времени."""

    date: str
    zone: str
    lines: tuple[Line, ...]
    commands: tuple[Command, ...] = ()

    def to_jsonl(self) -> str:
        """JSONL по времени: пакет трекера на строку, время отметок в часовом поясе дня, команды отдельными строками."""
        rows = [(line.at_s, 0, _payload(line, self.date, self.zone)) for line in self.lines]
        rows += [(command.at_s, 1, _command_row(command)) for command in self.commands]
        rows.sort(key=lambda row: row[:2])
        return "".join(json.dumps(row[2], ensure_ascii=False, separators=(",", ":")) + "\n" for row in rows)

    def statuses(self) -> tuple[tuple[str, Status], ...]:
        """Все статусы с id инженера в порядке строк."""
        return tuple((line.engineer_id, event) for line in self.lines for event in line.events)

    def points(self, engineer_id: str | None = None) -> tuple[tuple[str, int, Coords], ...]:
        """Отметки по инженеру или всех инженеров: id, секунда и точка."""
        return tuple(
            (line.engineer_id, line.at_s, point)
            for line in self.lines
            if engineer_id is None or line.engineer_id == engineer_id
            for point in line.points
        )


@dataclass(frozen=True)
class Timing:
    """Фактические секунды визита: при прерывании start и finish пусты, end это уход."""

    stop: Stop
    depart_s: int
    arrive_s: int
    start_s: int | None
    finish_s: int | None
    end_s: int
    interrupted: bool = False
    forgot_arrived: bool = False
    gap: tuple[int, int] | None = None
    stall: tuple[int, int] | None = None


def parse_incidents(text: str) -> tuple[Incident, ...]:
    """Сценарий по имени demo, all, none или списку видов через запятую."""
    name = text.strip().lower()
    if name in ("", "demo", "all"):
        return default_incidents()
    if name == "none":
        return ()
    return tuple(_incident(item.strip()) for item in name.split(",") if item.strip())


def default_incidents() -> tuple[Incident, ...]:
    """Сценарий демонстрационного дня: по одному происшествию каждого вида, у каждого свой инженер."""
    return tuple(Incident(kind) for kind in KINDS)


def read_day(plan: Mapping, paths: Mapping) -> DayReplay:
    """День повтора из ответов kernel.plan и kernel.paths; без плана или с чужим id это ValueError."""
    selected = plan.get("plan")
    if not isinstance(selected, Mapping):
        raise ValueError("у дня нет выбранного плана")
    shown = paths.get("plan")
    if isinstance(shown, Mapping) and shown.get("id") not in (None, selected.get("id")):
        raise ValueError("kernel.paths вернул другой план")
    orders = {order["id"]: order.get("point") for order in plan.get("orders", ())}
    shifts = {item["id"]: (item.get("window") or {}).get("end") for item in plan.get("engineers", ())}
    lines = paths.get("legs") or {}
    flags = paths.get("estimated") or {}
    engineers = []
    for engineer_id, route in sorted((plan.get("routes") or {}).items()):
        visits = tuple(route.get("visits") or ())
        if not visits:
            continue
        stops = tuple(_stop(visit, orders.get(visit["order_id"])) for visit in visits)
        drawn = tuple(tuple(tuple(point) for point in line) for line in lines.get(engineer_id, ()))
        legs, estimated = _legs(stops, drawn, tuple(flags.get(engineer_id, ())))
        shift_end = shifts.get(engineer_id)
        engineers.append(EngineerDay(engineer_id, stops, legs, estimated, None if shift_end is None else shift_end * 60))
    if not engineers:
        raise ValueError("в плане нет визитов")
    day = plan.get("day") or {}
    fields = day.get("fields") or {}
    return DayReplay(str(day.get("date", "")), str(fields.get("timezone", "Europe/Moscow")), tuple(engineers))


def generate(day: DayReplay, seed: int = 0, incidents: Sequence[Incident] | str | None = None) -> Replay:
    """Повтор дня по seed: шум 8 м, скорость в пределах 15 процентов, происшествия сценария."""
    chosen = parse_incidents(incidents) if isinstance(incidents, str) else tuple(incidents or ())
    for incident in chosen:
        if incident.kind not in KINDS:
            raise ValueError(f"неизвестное происшествие {incident.kind}")
    by_engineer = place_incidents(day.engineers, chosen)
    lines = []
    for engineer in day.engineers:
        lines += _engineer_lines(engineer, by_engineer.get(engineer.engineer_id, ()), seed)
    lines.sort(key=lambda line: (line.at_s, line.engineer_id))
    commands = tuple(_new_order(day, incident) for incident in chosen if incident.kind == NEW_ORDER)
    return Replay(day.date, day.zone, tuple(lines), commands)


def check_clean(plan: Mapping, today: Mapping, first_s: int) -> None:
    """День без фактов с поля и с часами не позже first_s, иначе ValueError: повтор нельзя ни собрать, ни проиграть."""
    clock_s = ((plan.get("day") or {}).get("fields") or {}).get("clock_s")
    if clock_s is not None and clock_s > first_s:
        raise ValueError(
            f"часы дня уже на {_hhmm(clock_s)}, а повтор начинается в {_hhmm(first_s)}: нужен чистый день, импортируйте его заново"
        )
    seen = sorted(today.get("actual") or {})
    if seen:
        raise ValueError(f"в дне уже есть факты с поля ({', '.join(seen)}): нужен чистый день, импортируйте его заново")


def _incident(kind: str) -> Incident:
    if kind not in KINDS:
        raise ValueError(f"неизвестное происшествие {kind}")
    return Incident(kind)


def place_incidents(
    engineers: Sequence[EngineerDay], incidents: Sequence[Incident]
) -> dict[str, tuple[tuple[Incident, int], ...]]:
    """Пара (инженер, визит) каждому происшествию: заданная или свой инженер с подходящим визитом; не хватило: ValueError."""
    found: dict[str, list[tuple[Incident, int]]] = {}
    taken: set[tuple[str, int]] = set()
    for incident in incidents:
        if incident.kind == NEW_ORDER:
            continue
        engineer, visit = _target(engineers, incident, taken)
        taken.add((engineer.engineer_id, visit))
        found.setdefault(engineer.engineer_id, []).append((incident, visit))
    return {engineer_id: tuple(items) for engineer_id, items in found.items()}


def _target(engineers: Sequence[EngineerDay], incident: Incident, taken: set[tuple[str, int]]) -> tuple[EngineerDay, int]:
    if incident.engineer is not None:
        if not 0 <= incident.engineer < len(engineers):
            raise ValueError(f"для происшествия {incident.kind} в плане нет инженера номер {incident.engineer}")
        engineer = engineers[incident.engineer]
        visit = _visit_for(engineer.stops, incident) if incident.visit is None else incident.visit
        if visit is None or not 0 <= visit < len(engineer.stops):
            raise ValueError(f"у инженера {engineer.engineer_id} нет визита для происшествия {incident.kind}")
        if (engineer.engineer_id, visit) in taken:
            raise ValueError(f"визит {visit} инженера {engineer.engineer_id} уже занят другим происшествием")
        return engineer, visit
    busy = {engineer_id for engineer_id, _ in taken}
    for engineer in engineers:
        visit = None if engineer.engineer_id in busy else _visit_for(engineer.stops, incident)
        if visit is not None:
            return engineer, visit
    raise ValueError(
        f"происшествию {incident.kind} не хватило инженера: каждому происшествию нужен свой инженер"
        f" с подходящим визитом, а в плане их {len(engineers)}, свободных подходящих нет"
    )


def _visit_for(stops: Sequence[Stop], incident: Incident) -> int | None:
    kind = incident.kind
    if kind == TRAFFIC:
        best = [index for index, stop in enumerate(stops) if stop.arrive_s - stop.depart_s >= 120 and stop.start_s - stop.arrive_s <= 300]
    elif kind == EARLY_FINISH:
        best = [index for index, stop in enumerate(stops) if stop.finish_s - stop.start_s >= ((incident.minutes or 20) + 10) * 60]
    elif kind in (NOT_HOME, REFUSE):
        best = [index for index, stop in enumerate(stops) if stop.finish_s - stop.start_s >= 10 * 60]
    elif kind == FORGOT_ARRIVED:
        best = [index for index, stop in enumerate(stops) if stop.start_s > stop.arrive_s] or list(range(len(stops)))
    else:
        best = [index for index, stop in enumerate(stops) if stop.arrive_s - stop.depart_s >= (incident.gap_s or GAP_S)]
    return best[0] if best else None


def _new_order(day: DayReplay, incident: Incident) -> Command:
    if incident.at_min is not None:
        at_s = incident.at_min * 60
    else:
        first = min(stop.depart_s for engineer in day.engineers for stop in engineer.stops)
        last = max(stop.finish_s for engineer in day.engineers for stop in engineer.stops)
        at_s = _ceil_step((first + last) // 2)
    return Command(at_s, FIRE_PRESET, {"index": incident.preset})


def _engineer_lines(engineer: EngineerDay, incidents: Sequence[tuple[Incident, int]], seed: int) -> list[Line]:
    timings = _timings(engineer, incidents)
    events: dict[int, list[Status]] = {}
    for index, timing in enumerate(timings):
        for event in _events(timing, index):
            if 0 <= event.at_s < DAY_S:
                events.setdefault(event.at_s, []).append(event)
    points: dict[int, list[Coords]] = {}
    rng = random.Random(f"{seed}:{engineer.engineer_id}:points")
    if timings:
        first = _ceil_step(timings[0].depart_s)
        tail_s = timings[-1].end_s + IDLE_TAIL_S
        last = max(timings[-1].end_s, min(tail_s, engineer.shift_end_s or tail_s))
        for at_s in range(first, min(last, DAY_S - 1) + 1, STEP_S):
            if _in_gap(timings, at_s):
                continue
            point = _locate(engineer, timings, at_s, seed, rng)
            if point is not None:
                points.setdefault(at_s, []).append(point)
    found = []
    for at_s in sorted(set(points) | set(events)):
        found.append(
            Line(
                at_s,
                engineer.engineer_id,
                tuple(points.get(at_s, ())),
                tuple(sorted(events.get(at_s, ()), key=lambda event: (event.visit, STATUS_ORDER[event.status]))),
            )
        )
    return found


def _timings(engineer: EngineerDay, incidents: Sequence[tuple[Incident, int]]) -> tuple[Timing, ...]:
    by_visit: dict[int, list[Incident]] = {}
    for incident, visit in incidents:
        by_visit.setdefault(visit, []).append(incident)
    found = []
    free_s = 0
    for index, stop in enumerate(engineer.stops):
        own = by_visit.get(index, ())
        depart_s = max(stop.depart_s, free_s)
        travel_s = max(0, stop.arrive_s - stop.depart_s)
        delay_s = sum((incident.minutes or 25) * 60 for incident in own if incident.kind == TRAFFIC)
        arrive_s = depart_s + travel_s + delay_s
        stall = (depart_s + travel_s // 2, depart_s + travel_s // 2 + delay_s) if delay_s else None
        common = (_forgot(own), _gap(own, depart_s, arrive_s), stall)
        interrupted = next((incident for incident in own if incident.kind in (NOT_HOME, REFUSE)), None)
        if interrupted is not None:
            wait_min = interrupted.wait_min or (NOT_HOME_WAIT_MIN if interrupted.kind == NOT_HOME else REFUSE_WAIT_MIN)
            end_s = arrive_s + wait_min * 60
            found.append(Timing(stop, depart_s, arrive_s, None, None, end_s, True, *common))
        else:
            start_s = max(arrive_s, stop.start_s)
            work_s = max(0, stop.finish_s - stop.start_s)
            early_s = sum((incident.minutes or 20) * 60 for incident in own if incident.kind == EARLY_FINISH)
            finish_s = max(start_s, start_s + work_s - early_s)
            found.append(Timing(stop, depart_s, arrive_s, start_s, finish_s, finish_s, False, *common))
        free_s = found[-1].end_s
    return tuple(found)


def _forgot(incidents: Iterable[Incident]) -> bool:
    return any(incident.kind == FORGOT_ARRIVED for incident in incidents)


def _gap(incidents: Iterable[Incident], depart_s: int, arrive_s: int) -> tuple[int, int] | None:
    gap_s = next((incident.gap_s or GAP_S for incident in incidents if incident.kind == SIGNAL_GAP), 0)
    if gap_s <= 0:
        return None
    travel_s = max(0, arrive_s - depart_s)
    start_s = depart_s + max(0, (travel_s - gap_s) // 2)
    return start_s, start_s + gap_s


def _events(timing: Timing, visit: int) -> list[Status]:
    order_id = timing.stop.order_id
    found = [Status(order_id, DEPARTED, timing.depart_s, visit)]
    if not timing.forgot_arrived:
        found.append(Status(order_id, ARRIVED, timing.arrive_s, visit))
    if timing.interrupted:
        found.append(Status(order_id, INTERRUPTED, timing.end_s, visit))
    else:
        start_s = timing.end_s if timing.start_s is None else timing.start_s
        finish_s = timing.end_s if timing.finish_s is None else timing.finish_s
        found.append(Status(order_id, STARTED, start_s, visit))
        found.append(Status(order_id, FINISHED, finish_s, visit))
    return found


def _in_gap(timings: Sequence[Timing], at_s: int) -> bool:
    return any(timing.gap is not None and timing.gap[0] <= at_s < timing.gap[1] for timing in timings)


def _locate(engineer: EngineerDay, timings: Sequence[Timing], at_s: int, seed: int, rng: random.Random) -> Coords | None:
    for index, timing in enumerate(timings):
        if at_s < timing.depart_s:
            return _noisy(timings[index - 1].stop.point, rng, WAIT_NOISE_M) if index else None
        if at_s <= timing.arrive_s:
            return _drive(engineer, timing, index, at_s, seed, rng)
        if at_s <= timing.end_s:
            return _noisy(timing.stop.point, rng, WAIT_NOISE_M)
    return _noisy(timings[-1].stop.point, rng, WAIT_NOISE_M) if timings else None


def _drive(engineer: EngineerDay, timing: Timing, index: int, at_s: int, seed: int, rng: random.Random) -> Coords:
    stalled_s = 0 if timing.stall is None else timing.stall[1] - timing.stall[0]
    moving_s = timing.arrive_s - timing.depart_s - stalled_s
    elapsed_s = at_s - timing.depart_s
    if timing.stall is not None:
        elapsed_s -= min(max(0, at_s - timing.stall[0]), stalled_s)
    share = 0.0 if moving_s <= 0 else min(1.0, max(0.0, elapsed_s / moving_s))
    phase = random.Random(f"{seed}:{engineer.engineer_id}:{index}:speed").random()
    warped = share + SPEED_SWING / TAU * (math.sin(TAU * (share + phase)) - math.sin(TAU * phase))
    leg = engineer.legs[index]
    point = point_along(leg, engineer.marks[index], min(1.0, max(0.0, warped)))
    if index < len(engineer.estimated) and engineer.estimated[index]:
        side_m = WANDER_M * math.sin(math.pi * share) * math.sin(TAU * (WANDER_WAVES * share + phase))
        point = _sideways(point, leg[0], leg[-1], side_m)
    return _noisy(point, rng)


def _sideways(point: Coords, start: Coords, end: Coords, side_m: float) -> Coords:
    scale = math.cos(math.radians(point[0]))
    north = (end[0] - start[0]) * METERS_PER_DEGREE
    east = (end[1] - start[1]) * METERS_PER_DEGREE * scale
    length = math.hypot(north, east)
    if length == 0:
        return point
    return point[0] + side_m * east / length / METERS_PER_DEGREE, point[1] - side_m * north / length / (METERS_PER_DEGREE * scale)


def _noisy(point: Coords, rng: random.Random, sigma_m: float = NOISE_M) -> Coords:
    north = rng.gauss(0.0, sigma_m)
    east = rng.gauss(0.0, sigma_m)
    lat = point[0] + north / METERS_PER_DEGREE
    lon = point[1] + east / (METERS_PER_DEGREE * math.cos(math.radians(point[0])))
    return round(lat, 6), round(lon, 6)


def _stop(visit: Mapping, point: Mapping | None) -> Stop:
    if point is None:
        raise ValueError(f"у заявки {visit.get('order_id')} нет точки")
    return Stop(
        str(visit["order_id"]),
        (float(point["lat"]), float(point["lon"])),
        int(visit["depart"]) * 60,
        int(visit["arrive"]) * 60,
        int(visit["start"]) * 60,
        int(visit["finish"]) * 60,
    )


def _legs(
    stops: Sequence[Stop], legs: Sequence[tuple[Coords, ...]], flags: Sequence[bool]
) -> tuple[tuple[tuple[Coords, ...], ...], tuple[bool, ...]]:
    found = []
    estimated = []
    for index, stop in enumerate(stops):
        line = tuple(legs[index]) if index < len(legs) and len(legs[index]) >= 2 else ()
        estimated.append(bool(flags[index]) if line and index < len(flags) else not line)
        if not line:
            previous = stops[index - 1].point if index else stop.point
            line = (previous, stop.point)
        found.append(line)
    return tuple(found), tuple(estimated)


def _payload(line: Line, day: str, zone: str) -> dict:
    found = {
        "device": line.engineer_id,
        "points": [{"time": _time(line.at_s, day, zone), "lat": point[0], "lon": point[1]} for point in line.points],
    }
    if line.events:
        found["events"] = [_status(event, line.engineer_id) for event in line.events]
    return found


def _status(event: Status, engineer_id: str) -> dict:
    return {
        "type": "status",
        "engineer_id": engineer_id,
        "order_id": event.order_id,
        "status": event.status,
        "at_s": event.at_s,
    }


def _time(at_s: int, day: str, zone: str) -> str:
    start = datetime.combine(Date.fromisoformat(day), Time(0), tzinfo=ZoneInfo(zone))
    return (start + timedelta(seconds=at_s)).isoformat()


def _command_row(command: Command) -> dict:
    return {"command": command.name, "args": dict(command.args), "at_s": command.at_s}


def _hhmm(at_s: int) -> str:
    return f"{at_s // 3600:02d}:{at_s % 3600 // 60:02d}"


def _ceil_step(at_s: int) -> int:
    return ((at_s + STEP_S - 1) // STEP_S) * STEP_S


