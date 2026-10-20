"""Симулятор поля: ведёт инженера по плановым визитам с шумом GPS, задержками и ответом клиента по seed."""

from __future__ import annotations

import math
import random
from bisect import bisect_left
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cached_property
from itertools import accumulate, pairwise

from pydantic import BaseModel, Field, model_validator

from planner.kernel import FROZEN
from planner.kernel.records import (
    ARRIVED,
    DEPARTED,
    FINISHED,
    INTERRUPTED,
    STARTED,
    Point,
    PositionFact,
    StatusFact,
    Visit,
)
from planner.kernel.vocabulary import DAY_MIN, MAX_SEED

PLUGIN = "field-sim"
SOURCE = f"{PLUGIN}.simulator"
DAY_S = 60 * DAY_MIN
PARK_KM = 0.05
EARTH_KM = 6371.0
METERS_PER_DEGREE = 111_320.0
ACCEPTED = "accepted"
FORGOT_BUTTON = "forgot-button"
NOT_HOME = "not-home"
FORGOT_VISIT = "forgot-visit"

Coords = tuple[float, float]
Pause = tuple[int, int] | None
Fact = PositionFact | StatusFact
Phase = tuple[float, tuple[Coords, ...]]


class Settings(BaseModel):
    """Симулятор включён, seed, шаг отметок, шум GPS, задержки, пеший путь от машины и вероятности ответа клиента."""

    model_config = FROZEN

    enabled: bool = False
    seed: int = Field(default=0, ge=0, le=MAX_SEED)
    step_s: int = Field(default=30, gt=0, le=3600)
    noise_m: float = Field(default=8.0, ge=0, le=1000)
    max_delay_min: int = Field(default=10, ge=0, le=240)
    walk_min: int = Field(default=2, ge=0, le=60)
    forgot_button: float = Field(default=0.05, ge=0, le=1)
    not_home: float = Field(default=0.03, ge=0, le=1)
    forgot_visit: float = Field(default=0.02, ge=0, le=1)
    wait_min: int = Field(default=10, ge=1, le=120)

    @model_validator(mode="after")
    def _chances_fit(self) -> Settings:
        if self.forgot_button + self.not_home + self.forgot_visit > 1:
            raise ValueError("forgot_button + not_home + forgot_visit must not exceed 1")
        return self


@dataclass(frozen=True)
class Leg:
    """Плановый визит, ломаная до адреса, место машины, шаги из дня и участки пути общественным транспортом."""

    visit: Visit
    path: tuple[Coords, ...]
    park: Coords | None = None
    reached: Mapping[str, int] = field(default_factory=dict)
    phases: tuple[Phase, ...] = ()


@dataclass(frozen=True)
class Crew:
    """Инженер для симуляции: визиты впереди по порядку, перерыв выбранного плана и едет ли он машиной."""

    engineer_id: str
    legs: tuple[Leg, ...]
    break_span: tuple[int, int] | None = None
    car: bool = False


@dataclass(frozen=True)
class Times:
    """Фактические секунды визита и ответ клиента; у not-home начало и конец это секунда прерывания."""

    engineer_id: str
    order_id: str
    departure_s: int
    arrival_s: int
    start_s: int
    finish_s: int
    pause: Pause
    outcome: str = ACCEPTED
    accepted_at_s: int | None = None
    late_s: int = 0


@dataclass(frozen=True)
class Simulated:
    """День симуляции: факты по возрастанию времени и визиты с ответом клиента."""

    facts: tuple[Fact, ...]
    visits: tuple[Times, ...]


@dataclass(frozen=True)
class Segment:
    """Движение по ломаной в интервале [start_s, end_s), на паузе положение не меняется."""

    start_s: int
    end_s: int
    path: tuple[Coords, ...]
    pause: Pause = None

    def moving_s(self, until_s: int) -> int:
        """Секунды движения от начала отрезка до until_s без паузы."""
        paused = 0
        if self.pause is not None:
            paused = max(0, min(self.pause[1], until_s) - max(self.pause[0], self.start_s))
        return until_s - self.start_s - paused

    def locate(self, at_s: int) -> Coords:
        """Точка на ломаной в момент внутри отрезка."""
        total = self.moving_s(self.end_s)
        if total <= 0:
            return self.path[-1]
        return point_along(self.path, self.marks, self.moving_s(at_s) / total)

    @cached_property
    def marks(self) -> tuple[float, ...]:
        """Пройденные километры у каждой точки ломаной, считаются раз на отрезок."""
        return tuple(accumulate((haversine_km(*a, *b) for a, b in pairwise(self.path)), initial=0.0))


@dataclass(frozen=True)
class Track:
    """Перемещения одного носителя (человек или машина) за день: отрезки по времени без пересечений."""

    home: Coords
    segments: tuple[Segment, ...] = ()

    def locate(self, at_s: int) -> Coords:
        """Точка носителя в момент at_s."""
        point = self.home
        for segment in self.segments:
            if at_s < segment.start_s:
                break
            if at_s < segment.end_s:
                return segment.locate(at_s)
            point = segment.path[-1]
        return point


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Расстояние по дуге большого круга в километрах."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi, dlmb = phi2 - phi1, math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlmb / 2) ** 2
    return 2 * EARTH_KM * math.asin(math.sqrt(a))


def path_km(path: Sequence[Coords]) -> float:
    """Длина ломаной в километрах."""
    return sum(haversine_km(*a, *b) for a, b in pairwise(path))


def cut_path(path: Sequence[Coords], share: float) -> tuple[Coords, ...]:
    """Начало ломаной до доли share её длины; последняя точка лежит на ломаной."""
    lengths = [haversine_km(*a, *b) for a, b in pairwise(path)]
    remaining = sum(lengths) * max(0.0, min(1.0, share))
    result = [path[0]]
    for (a, b), length in zip(pairwise(path), lengths):
        if remaining <= length:
            part = remaining / length if length else 0
            return (*result, (a[0] + (b[0] - a[0]) * part, a[1] + (b[1] - a[1]) * part))
        result.append(b)
        remaining -= length
    return tuple(result)


def point_along(path: Sequence[Coords], marks: Sequence[float], share: float) -> Coords:
    """Точка на доле share длины ломаной по пройденным километрам marks у её точек."""
    if len(path) < 2:
        return path[-1]
    reach = marks[-1] * max(0.0, min(1.0, share))
    index = bisect_left(marks, reach, 1, len(marks) - 1)
    a, b = path[index - 1], path[index]
    length = marks[index] - marks[index - 1]
    part = min(1.0, (reach - marks[index - 1]) / length) if length else 0.0
    return a[0] + (b[0] - a[0]) * part, a[1] + (b[1] - a[1]) * part


def window(facts: Sequence[Fact], since_s: int, until_s: int) -> Sequence[Fact]:
    """Срез отсортированных по времени фактов по окну [since_s, until_s)."""
    return facts[bisect_left(facts, since_s, key=_at) : bisect_left(facts, until_s, key=_at)]


def _at(fact: Fact) -> int:
    return fact.at_s


def simulate(
    crews: Iterable[Crew],
    settings: Settings,
    now_s: int = 0,
    source: str = SOURCE,
    forced_not_home: frozenset[str] = frozenset(),
) -> Simulated:
    """Факты дня по времени (в одну секунду статус раньше отметки) и визиты; шаг начатого визита не раньше now_s."""
    facts: list[Fact] = []
    visits: list[Times] = []
    for crew in crews:
        if crew.legs:
            found, times = _crew_day(crew, settings, now_s, source, forced_not_home)
            facts += found
            visits += times
    inside = sorted((fact for fact in facts if fact.at_s < DAY_S), key=_at)
    return Simulated(tuple(inside), tuple(visits))


def _crew_day(
    crew: Crew,
    settings: Settings,
    now_s: int,
    source: str,
    forced_not_home: frozenset[str] = frozenset(),
) -> tuple[list[Fact], list[Times]]:
    rng = random.Random(f"{settings.seed}:{crew.engineer_id}")
    first_s = 60 * crew.legs[0].visit.depart
    visits: list[Times] = []
    free_s = 0
    for leg in crew.legs:
        delay_s = 60 * rng.randint(0, settings.max_delay_min)
        times = _timing(crew, leg, settings, first_s, free_s, delay_s, forced_not_home=forced_not_home)
        if leg.reached or times.departure_s < now_s <= times.finish_s:
            times = _timing(crew, leg, settings, first_s, free_s, delay_s, now_s, forced_not_home)
        visits.append(times)
        free_s = times.finish_s
    tracks = _tracks(crew, visits, 60 * settings.walk_min)
    fixes = _fixes(crew.engineer_id, tracks, first_s, free_s, rng, settings, source)
    return [*_statuses(crew.legs, visits, source), *fixes], visits


def _timing(
    crew: Crew,
    leg: Leg,
    settings: Settings,
    first_s: int,
    free_s: int,
    delay_s: int,
    floor: int = 0,
    forced_not_home: frozenset[str] = frozenset(),
) -> Times:
    """Визит со сдвигом от опоздания, задержкой в дороге и ответом клиента; шаги из дня как есть, новые от floor."""
    visit, reached = leg.visit, leg.reached
    planned_departure = 60 * visit.depart
    departure = reached.get(DEPARTED, max(planned_departure, free_s, floor))
    shift = departure - planned_departure
    arrival = reached.get(ARRIVED, max(60 * visit.arrive + shift + delay_s, floor))
    pause = _pause(crew.break_span, planned_departure, 60 * visit.arrive, shift)
    outcome, accepted_at_s, late_s = _answer(visit.order_id, settings, first_s, 60 * visit.arrive, forced_not_home)
    if outcome == NOT_HOME:
        given_up = max(arrival + 60 * settings.wait_min, floor)
        return Times(crew.engineer_id, visit.order_id, departure, arrival, given_up, given_up, pause, outcome)
    ready = max(arrival, 60 * visit.start)
    start = reached.get(STARTED, max(ready + late_s, floor))
    finish = reached.get(FINISHED, max(start + 60 * (visit.finish - visit.start), floor))
    return Times(
        crew.engineer_id,
        visit.order_id,
        departure,
        arrival,
        start,
        finish,
        pause,
        outcome,
        accepted_at_s,
        late_s,
    )


def _answer(
    order_id: str,
    settings: Settings,
    earliest_s: int,
    latest_s: int,
    forced_not_home: frozenset[str] = frozenset(),
) -> tuple[str, int | None, int]:
    """Ответ клиента по seed заявки: исход, секунда подтверждения и опоздание клиента к началу работы."""
    if order_id in forced_not_home:
        return NOT_HOME, None, 0
    rng = random.Random(f"{settings.seed}:{order_id}:answer")
    draw = rng.random()
    if draw < settings.forgot_button:
        return FORGOT_BUTTON, None, 0
    if draw < settings.forgot_button + settings.not_home:
        return NOT_HOME, None, 0
    if draw < settings.forgot_button + settings.not_home + settings.forgot_visit:
        return FORGOT_VISIT, None, 60 * rng.randint(1, settings.wait_min)
    return ACCEPTED, rng.randint(earliest_s, latest_s), 0


def _pause(span: tuple[int, int] | None, departure_s: int, arrival_s: int, shift_s: int) -> Pause:
    if span is None:
        return None
    start = max(60 * span[0], departure_s)
    end = min(60 * span[1], arrival_s)
    return (start + shift_s, end + shift_s) if start < end else None


def _statuses(legs: Sequence[Leg], visits: Sequence[Times], source: str) -> list[StatusFact]:
    """Шаги визитов, которых ещё нет в дне; у визита, законченного в дне, новых шагов нет."""
    return [
        StatusFact(times.engineer_id, times.order_id, status, at_s, source)
        for leg, times in zip(legs, visits)
        if FINISHED not in leg.reached
        for status, at_s in _steps(times)
        if status not in leg.reached
    ]


def _steps(times: Times) -> tuple[tuple[str, int], ...]:
    reached = ((DEPARTED, times.departure_s), (ARRIVED, times.arrival_s))
    if times.outcome == NOT_HOME:
        return (*reached, (INTERRUPTED, times.finish_s))
    return (*reached, (STARTED, times.start_s), (FINISHED, times.finish_s))


def _tracks(crew: Crew, visits: Sequence[Times], walk_s: int) -> dict[str, Track]:
    entrance = crew.legs[0].path[0]
    if not crew.car:
        moves = (segment for leg, times in zip(crew.legs, visits) for segment in _phased(times, leg))
        return {"person": Track(entrance, tuple(moves))}
    person: list[Segment] = []
    drives: list[Segment] = []
    for leg, times in zip(crew.legs, visits):
        walks, drive = _car_leg(times, leg, drives[-1].path[-1] if drives else entrance, walk_s)
        person += walks
        drives.append(drive)
    return {"person": Track(entrance, tuple(person)), "car": Track(entrance, tuple(drives))}


def _phased(times: Times, leg: Leg) -> tuple[Segment, ...]:
    """Отрезки участков пути по их минутам, растянутым на время в пути без перерыва; ожидание стоит на остановке."""
    pause = times.pause
    paused = pause[1] - pause[0] if pause else 0
    total = sum(minutes for minutes, _ in leg.phases)
    moving = times.arrival_s - times.departure_s - paused
    if total <= 0 or moving <= 0:
        return (Segment(times.departure_s, times.arrival_s, leg.path, pause),)

    def wall(done: float) -> int:
        at_s = times.departure_s + round(moving * done / total)
        return at_s + paused if pause and at_s > pause[0] else at_s

    ends = [*(wall(done) for done in accumulate(minutes for minutes, _ in leg.phases[:-1])), times.arrival_s]
    starts = [times.departure_s, *ends[:-1]]
    return tuple(Segment(start, end, path, pause) for start, end, (_, path) in zip(starts, ends, leg.phases))


def _car_leg(times: Times, leg: Leg, car_at: Coords, walk_s: int) -> tuple[tuple[Segment, ...], Segment]:
    """Отрезки человека (к машине, в машине, к подъезду) и отрезок машины до места стоянки."""
    path = leg.path
    road = _car_path(path, car_at, leg.park)
    walk = min(walk_s, (times.arrival_s - times.departure_s) // 2)
    back = walk if car_at != path[0] else 0
    drive = Segment(times.departure_s + back, times.arrival_s - walk, road, times.pause)
    walks = (
        Segment(times.departure_s, drive.start_s, (path[0], car_at)),
        drive,
        Segment(drive.end_s, times.arrival_s, (road[-1], path[-1])),
    )
    return walks, drive


def _car_path(path: tuple[Coords, ...], car_at: Coords, park: Coords | None) -> tuple[Coords, ...]:
    """Дорога машины до места: заданная точка или обрыв ломаной за PARK_KM до адреса."""
    if park is not None:
        road = (point for point in path[1:-1] if point not in (path[0], path[-1]))
        return (car_at, *road, park)
    length = path_km(path)
    if length <= PARK_KM:
        return (car_at,)
    return (car_at, *cut_path(path, 1 - PARK_KM / length)[1:])


def _fixes(
    engineer_id: str,
    tracks: dict[str, Track],
    first_s: int,
    last_s: int,
    rng: random.Random,
    settings: Settings,
    source: str,
) -> list[PositionFact]:
    found = []
    for at_s in range(first_s, last_s + 1, settings.step_s):
        for carrier, track in tracks.items():
            lat, lon = track.locate(at_s)
            north, east = rng.gauss(0, settings.noise_m), rng.gauss(0, settings.noise_m)
            point = Point(
                round(lat + north / METERS_PER_DEGREE, 6),
                round(lon + east / (METERS_PER_DEGREE * math.cos(math.radians(lat))), 6),
            )
            found.append(PositionFact(engineer_id, at_s, point, carrier, source))
    return found
