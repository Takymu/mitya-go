"""Поставщик travel-time:public: минуты по частотному графу, линии отрезков и участки поездки для карты."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from itertools import groupby, pairwise
from pathlib import Path
from typing import Annotated, Any

import numpy as np
from pydantic import BaseModel, Field

from planner.kernel import FROZEN
from planner.kernel.api import EstimatedLine, Line, View
from planner.kernel.messages import Message, message
from planner.kernel.records import Point
from planner.kernel.route_geometry import MAX_WAYPOINTS, osrm_route_shape
from planner.kernel.vocabulary import TravelMatrix
from planner.plugins.travel_transit import network
from planner.plugins.travel_transit.network import Leg

PLUGIN = "travel-transit"
PUBLIC = "public"
PROFILE_OVERHEAD_MIN = 12.0
PROFILE_SEGMENTS = ((0.0, 3.0, 14.0), (3.0, 15.0, 20.0), (15.0, math.inf, 45.0))
MAX_TRIP_POINTS = 100

Latitude = Annotated[float, Field(ge=-90, le=90)]
Longitude = Annotated[float, Field(ge=-180, le=180)]


class TripArgs(BaseModel):
    """Точки маршрута [широта, долгота] по порядку; shapes=False оставляет линии графа без внешнего сервиса."""

    model_config = FROZEN

    points: tuple[tuple[Latitude, Longitude], ...] = Field(min_length=2, max_length=MAX_TRIP_POINTS)
    shapes: bool = True


class TripLeg(BaseModel):
    """Участок поездки для слоя карты: вид, линия, цвет, ломаная [широта, долгота] и подпись."""

    model_config = FROZEN

    mode: str
    line: str
    color: str
    path: tuple[tuple[float, float], ...]
    text: Message
    estimated: bool
    path_source: str


class TripAnswer(BaseModel):
    """Участки каждого отрезка маршрута (пусто вне сети транспорта) и подпись источников данных."""

    model_config = FROZEN

    trips: tuple[tuple[TripLeg, ...], ...]
    attribution: Message


def profile_minutes(km):
    """Профиль скорости общественного транспорта первого этапа: надбавка и кусочно-постоянная скорость."""
    distance = np.asarray(km, dtype=float)
    riding = sum(np.clip(distance - low, 0.0, high - low) / speed * 60.0 for low, high, speed in PROFILE_SEGMENTS)
    return np.where(distance > 0, PROFILE_OVERHEAD_MIN + riding, 0.0)


def road_km(coords: Sequence[tuple[float, float]]) -> np.ndarray:
    """Расстояния по прямой с коэффициентом извилистости, как в модели без дорог первого этапа."""
    straight = network.haversine_matrix(coords)
    km = straight * network.detour_factor(straight)
    np.fill_diagonal(km, 0.0)
    return km


def coords_of(points: Sequence[Point]) -> tuple[tuple[float, float], ...]:
    return tuple((float(point.lat), float(point.lon)) for point in points)


def trip_legs(legs: Sequence[Leg]) -> tuple[TripLeg, ...]:
    """Участки поездки в ответе trip; минуты округлены по нарастающему итогу, их сумма равна минутам матрицы."""
    ends = np.rint(np.cumsum([(leg.wait_min, leg.minutes) for leg in legs]))
    whole = np.diff(ends, prepend=0.0).astype(int).reshape(-1, 2).tolist()
    return tuple(
        TripLeg(
            mode=leg.mode,
            line=leg.line,
            color=leg.color,
            path=tuple(leg.path),
            text=leg_text(leg, *minutes),
            estimated=leg.path_source == "estimated",
            path_source=leg.path_source,
        )
        for leg, minutes in zip(legs, whole)
    )


def leg_text(leg: Leg, wait: int, minutes: int) -> Message:
    """Подпись участка на языке диспетчера."""
    if leg.mode == "walk":
        return message(PLUGIN, "walk", minutes=minutes)
    return message(
        PLUGIN,
        "ride",
        mode=leg.mode,
        line=leg.line,
        board=leg.board,
        alight=leg.alight,
        wait=wait,
        minutes=minutes,
    )


@dataclass(frozen=True)
class Transit:
    """Поставщик travel-time:public по частотному графу из папки данных; вне сети профиль скорости."""

    folder: Path
    cache_dir: Path | None = None
    shipped_dir: Path | None = None
    shape_urls: Mapping[str, str] = field(default_factory=dict)

    def matrix(self, points: Sequence[Point], view: View) -> TravelMatrix:
        """Минуты по графу у остановок, пара с точкой вне сети по профилю скорости с заметкой; метры по прямой."""
        coords = coords_of(points)
        km = road_km(coords)
        by_graph, covered = network.cached_minutes(self.folder, coords)
        if not covered.all():
            view.note(message(PLUGIN, "uncovered", count=int((~covered).sum())))
        both = covered[:, None] & covered[None, :]
        minutes = np.where(both, np.rint(by_graph), np.rint(profile_minutes(km))).astype(np.int64)
        np.fill_diagonal(minutes, 0)
        return TravelMatrix(time_min=minutes.tolist(), distance_m=np.rint(km * 1000.0).astype(np.int64).tolist())

    def path(self, points: Sequence[Point], view: View) -> tuple[Line | EstimatedLine | None, ...]:
        """Линия каждого отрезка через участки поездки; отрезок вне сети None, база рисует его прямой."""
        lines: list[Line | EstimatedLine | None] = []
        for legs in self.legs(coords_of(points), view):
            if legs is None:
                lines.append(None)
                continue
            line = tuple(point for leg in legs for point in leg.path)
            lines.append(EstimatedLine(line) if any(leg.path_source == "estimated" for leg in legs) else line)
        return tuple(lines)

    def trip(self, args: Mapping[str, Any], view: View) -> TripAnswer:
        """Запрос trip: участки каждого отрезка с линией, цветом и подписью и подпись источников данных."""
        checked = TripArgs.model_validate(args)
        trips = tuple(trip_legs(legs or ()) for legs in self.legs(checked.points, view if checked.shapes else None))
        return TripAnswer(trips=trips, attribution=message(PLUGIN, "attribution"))

    def legs(self, coords: Sequence[tuple[float, float]], view: View | None = None) -> list[list[Leg] | None]:
        graph = network.load(self.folder)
        trips = [graph.trip(origin, target) for origin, target in pairwise(coords)]
        if self.cache_dir is None or view is None or not view.settings.get("external_shapes", True):
            return trips
        return [None if legs is None else [self.display_leg(leg) for leg in legs] for legs in trips]

    def display_leg(self, leg: Leg) -> Leg:
        """Геометрия карты через все точки участка без изменения его времени и ожидания."""
        if leg.mode not in ("walk", "bus", "tram") or leg.path_source == "line":
            return leg
        points = [point for point, _ in groupby(leg.path)]
        if len(points) < 2:
            return leg
        profile = "foot" if leg.mode == "walk" else "car"
        path: list[tuple[float, float]] = []
        for start in range(0, len(points) - 1, MAX_WAYPOINTS - 1):
            span = points[start : start + MAX_WAYPOINTS]
            shape = osrm_route_shape(span, profile, self.cache_dir, self.shipped_dir, self.shape_urls.get(profile))
            if shape is None:
                return leg
            path.extend(shape[1:] if path else shape)
        return replace(leg, path=path, path_source="routed-foot" if profile == "foot" else "road")
