"""Модель парковки для плана и симуляции: одна вероятность "парковка полна" и одна цепочка кандидатов."""

from __future__ import annotations

import hashlib
import math
import random
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import accumulate
from operator import mul
from statistics import NormalDist, fmean
from typing import Any

from planner.kernel.api import Arrival, View
from planner.kernel.evaluation import Evaluation, Explanation
from planner.kernel.messages import message
from planner.kernel.records import Engineer, Order, Point, Vehicle
from planner.plugins.parking.records import (
    Candidate,
    Parking,
    ParkingConfig,
    candidates,
)

PLUGIN = "parking"
CAR = "car"
NOON = 720
QUANTILES = tuple(NormalDist().inv_cdf((m + 0.5) / 16) for m in range(16))


@dataclass(frozen=True)
class Attempt:
    """Попытка встать: кандидат и вероятность, что все его места заняты."""

    candidate: Candidate
    full: float


@dataclass(frozen=True)
class Expected:
    """Ожидаемые минуты поиска места и пешего пути от места до подъезда."""

    search_min: float
    walk_min: float


@dataclass(frozen=True)
class ActualParking:
    """Место и попытки того же исхода, который использует симулятор поля."""

    spot: Point
    tried: tuple[Point, ...]
    search_minutes: int
    walk_minutes: int


@dataclass(frozen=True)
class ParkingVisit:
    """Парковка машинного визита для карты и карточки заявки."""

    engineer_id: str
    order_id: str
    spot: Point
    kind: str
    search_minutes: int
    walk_minutes: int
    arrive_at_s: int
    walk_m: float
    actual: ActualParking


@dataclass(frozen=True)
class ParkingPlan:
    """Парковки визитов выбранного или запрошенного плана."""

    visits: tuple[ParkingVisit, ...] = ()


def full_chance(occupancy: float, slots: int, spread: float) -> float:
    """Вероятность, что все slots мест заняты: медиана занятости с логит-нормальным разбросом между парковками."""
    if occupancy >= 1.0:
        return 1.0
    if occupancy <= 0.0:
        return 0.0
    base = math.log(occupancy / (1.0 - occupancy))
    return fmean((1.0 / (1.0 + math.exp(-(base + spread * z)))) ** slots for z in QUANTILES)


def stable_seed(value: str, seed: int) -> int:
    """Seed из строки и общего seed, одинаковый между запусками."""
    return int.from_bytes(hashlib.sha256(f"{seed}|{value}".encode()).digest()[:8], "big")


def window_middle(order: Order | None) -> int:
    """Минута середины окна клиента; без окна полдень."""
    fields = order.fields if order else {}
    start, end = fields.get("window_start"), fields.get("window_end")
    return (int(start) + int(end)) // 2 if start is not None and end is not None else NOON


@dataclass(frozen=True)
class ParkingModel:
    """Поставщик arrival:car: ожидаемые минуты для матрицы и случайный исход для симуляции по одной модели."""

    config: ParkingConfig
    parkings: tuple[Parking, ...]
    near: dict[tuple[float, float], tuple[Candidate, ...]] = field(default_factory=dict, compare=False, repr=False)

    def attempts(self, point: Point, hour: int, spread: float) -> tuple[Attempt, ...]:
        """Попытки по кругу кандидатов у адреса в этот час, не больше max_attempts."""
        place = (point.lat, point.lon)
        options = self.near.get(place) or self.near.setdefault(place, candidates(self.config, *place, self.parkings))
        chosen = (options[k % len(options)] for k in range(self.config.max_attempts))
        return tuple(Attempt(item, self.full(item.parking, hour, spread)) for item in chosen)

    def full(self, parking: Parking, hour: int, spread: float) -> float:
        occupancy = self.config.zone_at(parking.lat, parking.lon).occupancy(hour)
        return full_chance(occupancy, parking.slots, spread)

    def at_door(self, point: Point, hour: int, spread: float) -> Expected:
        """Ожидание поиска и пешего пути: S_k вероятность неудачи первых k попыток, при всех неудачах последний кандидат."""
        tries = self.attempts(point, hour, spread)
        survive = tuple(accumulate((item.full for item in tries), mul, initial=1.0))
        walks = tuple(self.config.walk_min(item.candidate.walk_m) for item in tries)
        found = sum(left * (1.0 - item.full) * walk for left, item, walk in zip(survive, tries, walks))
        return Expected(
            search_min=self.config.zone_at(point.lat, point.lon).attempt_min * sum(survive[:-1]),
            walk_min=found + survive[-1] * walks[-1],
        )

    def expected(self, points: Sequence[Point], orders: Sequence[str | None], view: View) -> Sequence[Arrival]:
        """Минуты прибытия и отъезда у узлов заявок в час середины окна; у старта ноль."""
        spread = float(view.settings["lot_spread_s"])
        return tuple(
            self.arrival(point, window_middle(view.get(Order, order_id)) // 60, spread) if order_id else Arrival()
            for point, order_id in zip(points, orders)
        )

    def arrival(self, point: Point, hour: int, spread: float) -> Arrival:
        minutes = self.at_door(point, hour, spread)
        return Arrival(arrive_min=round(minutes.search_min + minutes.walk_min), leave_min=round(minutes.walk_min))

    def sample(self, point: Point, at: int, seed: int, view: View) -> Arrival:
        """Исход поиска в минуту at по тем же попыткам и вероятностям, что ожидание плана."""
        tries = self.attempts(point, at // 60, float(view.settings["lot_spread_s"]))
        rng = random.Random(stable_seed(f"{PLUGIN}|{point.lat:.5f},{point.lon:.5f}|{at}", seed))
        made = next((k + 1 for k, item in enumerate(tries) if rng.random() >= item.full), len(tries))
        place = tries[made - 1].candidate
        search = self.config.zone_at(point.lat, point.lon).attempt_min * made
        walk = self.config.walk_min(place.walk_m)
        return Arrival(
            arrive_min=round(search + walk),
            leave_min=round(walk),
            park=spot(place.parking),
            tried=tuple(spot(item.candidate.parking) for item in tries[:made]),
        )

    def read_plan(self, args: Mapping[str, Any], view: View) -> ParkingPlan:
        """Ожидание модели и исход с теми же минутой и seed, что у симулятора поля."""
        if view.plan is None:
            return ParkingPlan()
        spread = float(view.settings["lot_spread_s"])
        seed = int(view.plan.params.settings.get("field-sim", {}).get("seed", 0))
        visits = []
        for route in view.evaluate(view.plan.routes, only=()).routes.values():
            if mode_of(view, route.engineer_id) != CAR:
                continue
            for visit in route.visits:
                order = view.get(Order, visit.order_id)
                if order is None or order.point is None:
                    continue
                hour = window_middle(order) // 60
                minutes = self.at_door(order.point, hour, spread)
                place = self.likely_spot(order.point, hour, spread)
                actual = self.sample(order.point, visit.arrive, seed, view)
                visits.append(ParkingVisit(
                    engineer_id=route.engineer_id,
                    order_id=order.id,
                    spot=spot(place),
                    kind=place.kind,
                    search_minutes=round(minutes.search_min),
                    walk_minutes=round(minutes.walk_min),
                    arrive_at_s=visit.arrive * 60,
                    walk_m=next(
                        item.candidate.walk_m
                        for item in self.attempts(order.point, hour, spread)
                        if item.candidate.parking == place
                    ),
                    actual=ActualParking(actual.park, actual.tried, actual.arrive_min - actual.leave_min, actual.leave_min),
                ))
        return ParkingPlan(tuple(visits))

    def likely_spot(self, point: Point, hour: int, spread: float) -> Parking:
        """Кандидат с наибольшей вероятностью конечной стоянки, включая последнюю вынужденную попытку."""
        tries = self.attempts(point, hour, spread)
        chances: dict[Parking, float] = {}
        remaining = 1.0
        for item in tries:
            place = item.candidate.parking
            chances[place] = chances.get(place, 0.0) + remaining * (1.0 - item.full)
            remaining *= item.full
        last = tries[-1].candidate.parking
        chances[last] += remaining
        return max(chances, key=chances.get)

    def explain(self, evaluation: Evaluation, view: View) -> Iterator[Explanation]:
        """Строка о парковке у каждого визита машинного маршрута, где машина переезжала."""
        spread = float(view.settings["lot_spread_s"])
        for route in evaluation.routes.values():
            if mode_of(view, route.engineer_id) != CAR:
                continue
            for visit in route.visits:
                order = view.get(Order, visit.order_id)
                if visit.travel_m <= 0 or order is None or order.point is None:
                    continue
                minutes = self.at_door(order.point, window_middle(order) // 60, spread)
                text = message(PLUGIN, "at-door", search=round(minutes.search_min), walk=round(minutes.walk_min))
                yield Explanation(text, order_id=order.id, engineer_id=route.engineer_id, topic="travel")


def spot(parking: Parking) -> Point:
    return Point(parking.lat, parking.lon)


def mode_of(view: View, engineer_id: str) -> str | None:
    """Вид транспорта инженера: машина парка, если задана, иначе свой."""
    engineer = view.get(Engineer, engineer_id)
    vehicle = view.get(Vehicle, engineer.vehicle_id) if engineer and engineer.vehicle_id else None
    return vehicle.mode if vehicle else engineer.mode if engineer else None
