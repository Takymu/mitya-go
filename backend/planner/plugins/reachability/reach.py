"""Зона досягаемости инженера в момент T: изохрона по виду транспорта и свободному времени и заявки в ней."""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, Field

from planner.kernel import FROZEN
from planner.kernel.api import Line, View
from planner.kernel.messages import Message, message
from planner.kernel.records import Engineer, EngineerState, Order, Point, Vehicle
from planner.kernel.vocabulary import DAY_MIN

PLUGIN = "reachability"
RAYS = 16
FASTEST_M_PER_MIN = 2000
EARTH_RADIUS_M = 6_371_000


class Settings(BaseModel):
    """Свободное время по умолчанию и точность границы зоны в метрах."""

    model_config = FROZEN

    budget_min: int = Field(default=30, ge=1, le=DAY_MIN)
    grid_step_m: int = Field(default=500, ge=50)


class ReachArgs(BaseModel):
    """Инженер и свободное время в минутах, без него budget_min из настроек; минута T из маршрута запроса."""

    model_config = FROZEN

    engineer_id: str
    budget_min: int | None = Field(default=None, ge=1, le=DAY_MIN)


class Reached(BaseModel):
    """Заявка в зоне и минуты до подъезда к ней."""

    model_config = FROZEN

    order_id: str
    minutes: int


class Reach(BaseModel):
    """Зона: откуда и с какой минуты, заявки по возрастанию минут, граница по лучам; без зоны причина reason."""

    model_config = FROZEN

    engineer_id: str
    budget_min: int
    title: Message
    origin: Point | None = None
    since: int | None = None
    orders: tuple[Reached, ...] = ()
    isochrone: Line = ()
    reason: Message | None = None


def reach(args: Mapping[str, Any], view: View) -> Reach:
    """Куда инженер успеет за свободное время из своей точки в момент запроса и какие открытые заявки в зоне."""
    engineer = view.get(Engineer, args["engineer_id"])
    if engineer is None:
        raise ValueError(message(PLUGIN, "no-engineer", engineer_id=args["engineer_id"]))
    settings = Settings.model_validate(view.settings)
    budget = args.get("budget_min") or settings.budget_min
    title = message(PLUGIN, "zone", name=engineer.name, minutes=budget)
    empty = Reach(engineer_id=engineer.id, budget_min=budget, title=title)
    state = view.day.engineers.get(engineer.id)
    if state is not None and state.closed:
        return empty.model_copy(update={"reason": message(PLUGIN, "unavailable")})
    origin = departure(engineer, state, view)
    if origin is None:
        return empty.model_copy(update={"reason": message(PLUGIN, "no-start")})
    mode = mode_of(engineer, view)
    orders = [order for order in view.all(Order) if order.point and order.id in view.day.pool]
    matrix = view.travel(mode, [origin, *(order.point for order in orders)], [None, *(order.id for order in orders)])
    if matrix is None:
        return empty.model_copy(update={"reason": message(PLUGIN, "no-travel", mode=mode)})
    reached = (
        Reached(order_id=order.id, minutes=minutes)
        for order, minutes in zip(orders, matrix.time_min[0][1:])
        if minutes <= budget
    )
    return empty.model_copy(
        update={
            "origin": origin,
            "since": view.evaluate({engineer.id: ()}).routes[engineer.id].end,
            "orders": tuple(sorted(reached, key=lambda item: item.minutes)),
            "isochrone": border(view, mode, origin, budget, settings.grid_step_m),
        }
    )


def departure(engineer: Engineer, state: EngineerState | None, view: View) -> Point | None:
    """Откуда инженер выезжает: выехавший из текущей точки, невыехавший со старта."""
    if state is not None and state.position is not None:
        return state.position
    start = view.start_point(engineer)
    return start.point if start else None


def mode_of(engineer: Engineer, view: View) -> str:
    """Вид транспорта: машины из парка, если она задана, иначе инженера."""
    vehicle = view.get(Vehicle, engineer.vehicle_id) if engineer.vehicle_id else None
    return vehicle.mode if vehicle else engineer.mode


def border(view: View, mode: str, origin: Point, budget: int, step_m: int) -> Line:
    """Граница зоны по RAYS лучам: двоичный поиск дальности до точности step_m, одна матрица на шаг поиска."""
    reached, gap = [0.0] * RAYS, float(budget * FASTEST_M_PER_MIN)
    while gap > step_m:
        gap /= 2
        probes = [distance + gap for distance in reached]
        matrix = view.travel(mode, [origin, *(shifted(origin, ray, probe) for ray, probe in enumerate(probes))])
        if matrix is None:
            return ()
        minutes = matrix.time_min[0][1:]
        reached = [probe if time <= budget else old for old, probe, time in zip(reached, probes, minutes)]
    return tuple((point.lat, point.lon) for point in (shifted(origin, ray, far) for ray, far in enumerate(reached)))


def shifted(origin: Point, ray: int, distance_m: float) -> Point:
    """Точка в distance_m от origin по лучу ray: лучи через равный угол от севера по часовой."""
    bearing = 2 * math.pi * ray / RAYS
    north = distance_m * math.cos(bearing) / EARTH_RADIUS_M
    east = distance_m * math.sin(bearing) / (EARTH_RADIUS_M * math.cos(math.radians(origin.lat)))
    return Point(origin.lat + math.degrees(north), origin.lon + math.degrees(east))
