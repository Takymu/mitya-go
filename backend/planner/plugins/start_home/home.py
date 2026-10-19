"""Дом инженера: из его данных или синтетическая точка в географии участка по правилу первого этапа."""

from __future__ import annotations

import hashlib
import math
import random
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from planner.kernel.records import Engineer, Point

EARTH_RADIUS_KM = 6371.0088
KM_PER_DEGREE = 111.2


@dataclass(frozen=True)
class Home:
    """Домашняя точка инженера id; synthetic значит, что точка рассчитана, а не взята из данных."""

    id: str
    point: Point
    synthetic: bool


def home_of(engineer: Engineer, office: Point | None, orders: Iterable[Point]) -> Home | None:
    """Дом из поля home, иначе синтетический около базы инженера или офиса; без опорной точки None."""
    given = point_of(engineer.fields.get("home"))
    if given:
        return Home(engineer.id, given, synthetic=False)
    anchor = point_of(engineer.fields.get("start")) or office
    if anchor is None:
        return None
    seed = stable_seed(f"home|{engineer.fields.get('workforce_id', '')}|{engineer.id}")
    return Home(engineer.id, synthetic_point(anchor, tuple(orders), random.Random(seed)), synthetic=True)


def synthetic_point(anchor: Point, orders: tuple[Point, ...], rng: random.Random) -> Point:
    """Точка в 3-15 км от опоры в сторону случайной заявки в 3-20 км, без таких заявок в случайную сторону."""
    nearby = [order for order in orders if 3 <= haversine_km(anchor, order) <= 20]
    if nearby:
        target = rng.choice(nearby)
        east = (target.lon - anchor.lon) * math.cos(math.radians(anchor.lat))
        angle = math.atan2(east, target.lat - anchor.lat) + rng.uniform(-0.5, 0.5)
    else:
        angle = rng.uniform(0, 2 * math.pi)
    radius = rng.uniform(3, 15)
    shrink = max(0.3, math.cos(math.radians(anchor.lat)))
    return Point(
        anchor.lat + radius * math.cos(angle) / KM_PER_DEGREE,
        anchor.lon + radius * math.sin(angle) / (KM_PER_DEGREE * shrink),
    )


def point_of(raw: Any) -> Point | None:
    """Точка из поля {address, lat, lon}; без числовых координат в пределах Земли None."""
    if not isinstance(raw, Mapping):
        return None
    try:
        lat, lon = float(raw["lat"]), float(raw["lon"])
    except (KeyError, TypeError, ValueError):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return Point(lat, lon, str(raw.get("address") or ""))


def stable_seed(value: str, seed: int = 42) -> int:
    """Зерно первого этапа: первые 8 байт sha256 от `seed|value`."""
    return int.from_bytes(hashlib.sha256(f"{seed}|{value}".encode()).digest()[:8], "big")


def haversine_km(a: Point, b: Point) -> float:
    """Расстояние по большому кругу в км."""
    phi1, phi2 = math.radians(a.lat), math.radians(b.lat)
    dphi, dlambda = phi2 - phi1, math.radians(b.lon - a.lon)
    h = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(h))
