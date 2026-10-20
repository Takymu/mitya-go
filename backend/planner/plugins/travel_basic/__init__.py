"""Плагин travel-basic: время и расстояние пешком, на велосипеде и запасное на общественном транспорте по прямой."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
from pydantic import BaseModel

from planner.kernel import FROZEN
from planner.kernel.api import Line, PluginApi, View
from planner.kernel.manifest import Manifest
from planner.kernel.messages import message
from planner.kernel.records import Point
from planner.kernel.vocabulary import TravelMatrix
from planner.plugins.travel_basic.geometry import MAX_WAYPOINTS, osrm_route_shape, split_legs

PLUGIN = "travel-basic"
EARTH_RADIUS_KM = 6371.0088
DETOUR_CALIBRATION = ((0.5, 1.74), (2.0, 1.61), (6.0, 1.48), (20.0, 1.25), (60.0, 1.19))
LOG_KM = np.log10([km for km, _ in DETOUR_CALIBRATION])
FACTORS = np.array([factor for _, factor in DETOUR_CALIBRATION])


class Settings(BaseModel):
    """Внешняя геометрия пеших и велосипедных маршрутов только для карты."""

    model_config = FROZEN

    external_shapes: bool = True


@dataclass(frozen=True)
class Profile:
    """Поставщик travel-time одного вида: надбавка и скорость по участкам пути (до км, км/ч), как у первого этапа."""

    mode: str
    overhead_min: float
    segments: tuple[tuple[float, float], ...]
    cache_dir: Path | None = None

    def matrix(self, points: Sequence[Point], view: View) -> TravelMatrix:
        """Минуты по профилю и метры по прямой с поправкой на извилистость; на месте ноль минут, заметка об оценке."""
        view.note(message(PLUGIN, "estimate", mode=self.mode))
        km = road_km(points)
        minutes = np.array([self.minutes(float(value)) for value in km.ravel()]).reshape(km.shape)
        return TravelMatrix(time_min=whole(minutes), distance_m=whole(km * 1000.0))

    def path(self, points: Sequence[Point], view: View) -> Sequence[Line | None] | None:
        """Пешая и велосипедная геометрия для карты; без ответа база рисует оценочную прямую."""
        if self.mode not in ("foot", "bike") or self.cache_dir is None:
            return None
        if not Settings.model_validate(view.settings).external_shapes:
            return None
        places = [(point.lat, point.lon) for point in points]
        lines: list[Line | None] = []
        for start in range(0, len(places) - 1, MAX_WAYPOINTS - 1):
            span = places[start : start + MAX_WAYPOINTS]
            shape = osrm_route_shape(span, self.mode, self.cache_dir)
            legs = split_legs(span, shape) if shape else [None] * (len(span) - 1)
            lines.extend(leg if leg is not None and len(leg) > 2 else None for leg in legs)
        return lines

    def minutes(self, distance_km: float) -> float:
        """Минуты на distance_km: надбавка и участки пути со своей скоростью."""
        if distance_km <= 0:
            return 0.0
        total, remaining, previous = self.overhead_min, distance_km, 0.0
        for upto_km, speed_kmh in self.segments:
            span = min(remaining, upto_km - previous)
            if span > 0:
                total += span / speed_kmh * 60.0
                remaining -= span
            previous = upto_km
            if remaining <= 0:
                break
        return total


PROFILES = {
    "foot": Profile("foot", 0.0, ((math.inf, 4.5),)),
    "bike": Profile("bike", 2.0, ((math.inf, 14.0),)),
    "public": Profile("public", 12.0, ((3.0, 14.0), (15.0, 20.0), (math.inf, 45.0))),
}

MANIFEST = Manifest(
    id=PLUGIN,
    version="1.0.0",
    contract="1.1",
    provides=tuple(f"travel-time:{mode}" for mode in PROFILES),
    settings=Settings.model_json_schema(),
    i18n=PLUGIN,
)


def register(api: PluginApi) -> None:
    """Поставщики travel-time:foot, travel-time:bike и запасной travel-time:public, запрос справки describe."""
    for mode, profile in PROFILES.items():
        api.add("travel-time", replace(profile, cache_dir=api.cache_dir), key=mode)
    api.add("queries", describe, key="describe")


def describe(args: Mapping[str, Any], view: View) -> str:
    """Справка по строке на вид: надбавка и скорости по участкам пути."""
    return "\n".join(
        view.text(message(PLUGIN, "describe", mode=mode, overhead=f"{profile.overhead_min:g}", speeds=speeds(profile)))
        for mode, profile in PROFILES.items()
    )


def speeds(profile: Profile) -> tuple[str, ...]:
    """Участки пути «от-до км: км/ч», у последнего нет верхней границы."""
    bounds = (0.0, *(upto for upto, _ in profile.segments))
    return tuple(
        f"{low:g}+: {speed:g}" if math.isinf(upto) else f"{low:g}-{upto:g}: {speed:g}"
        for low, (upto, speed) in zip(bounds, profile.segments)
    )


def road_km(points: Sequence[Point]) -> np.ndarray:
    """Километры по прямой, умноженные на коэффициент извилистости; на диагонали ноль."""
    lat = np.radians(np.array([point.lat for point in points], dtype=float))
    lon = np.radians(np.array([point.lon for point in points], dtype=float))
    dlat = lat[:, None] - lat[None, :]
    dlon = lon[:, None] - lon[None, :]
    h = np.sin(dlat / 2) ** 2 + np.cos(lat)[:, None] * np.cos(lat)[None, :] * np.sin(dlon / 2) ** 2
    straight = 2 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(np.clip(h, 0.0, 1.0)))
    km = straight * np.interp(np.log10(np.maximum(straight, 1e-6)), LOG_KM, FACTORS)
    np.fill_diagonal(km, 0.0)
    return km


def whole(values: np.ndarray) -> tuple[tuple[int, ...], ...]:
    """Матрица целых, округление как у первого этапа (np.rint)."""
    return tuple(map(tuple, np.rint(values).astype(np.int64).tolist()))
