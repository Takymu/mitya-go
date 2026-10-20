"""Внешняя геометрия пеших и велосипедных маршрутов для карты."""

from __future__ import annotations

import hashlib
import itertools
import json
import math
from collections.abc import Sequence
from pathlib import Path

import httpx
import numpy as np

from planner.kernel.api import Line

OSRM_PROFILE = "driving"
MAX_WAYPOINTS = 25
LEG_SLACK_KM = 0.5
EARTH_RADIUS_KM = 6371.0088
Place = tuple[float, float]


def osrm_cache_key(points: list[tuple[float, float]], profile: str = OSRM_PROFILE) -> str:
    """Имя файла кэша для ответа OSRM по этим точкам."""
    payload = json.dumps(
        [[round(lat, 6), round(lon, 6)] for lat, lon in points], separators=(",", ":")
    )
    return hashlib.sha256(f"{profile}|{payload}".encode()).hexdigest()[:16]


def osrm_route_shape(
    points: list[tuple[float, float]], profile: str, cache_dir: Path
) -> tuple[tuple[float, float], ...] | None:
    """Геометрия FOSSGIS для карты из кэша или сети с коротким ожиданием; ошибка даёт None."""
    cached = cache_dir / f"{osrm_cache_key(points, profile)}.json"
    try:
        line = _route_shape(json.loads(cached.read_text(encoding="utf-8")))
        if line is not None:
            return line
    except (OSError, ValueError):
        pass
    coordinates = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in points)
    url = f"https://routing.openstreetmap.de/routed-{profile}/route/v1/{OSRM_PROFILE}/{coordinates}"
    try:
        response = httpx.get(url, params={"overview": "full", "geometries": "geojson"}, timeout=2.0)
        response.raise_for_status()
        payload = response.json()
        if payload.get("code") != "Ok":
            return None
        line = _route_shape(payload["routes"][0]["geometry"]["coordinates"], lon_first=True)
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, AttributeError):
        return None
    if line is not None:
        try:
            cached.parent.mkdir(parents=True, exist_ok=True)
            cached.write_text(json.dumps(line), encoding="utf-8")
        except OSError:
            pass
    return line


def _route_shape(raw, lon_first: bool = False) -> tuple[tuple[float, float], ...] | None:
    """Линия из конечных координат в пределах Земли, в порядке широта, долгота."""
    try:
        values = np.array(raw, dtype=float)
    except (TypeError, ValueError):
        return None
    if values.ndim != 2 or values.shape[1] != 2 or len(values) < 2:
        return None
    if lon_first:
        values = values[:, ::-1]
    if not np.isfinite(values).all() or not (np.abs(values) <= (90.0, 180.0)).all():
        return None
    return tuple((lat, lon) for lat, lon in values.tolist())



def split_legs(places: Sequence[Place], line: Sequence[Sequence[float]]) -> list[Line]:
    """Делит линию маршрута у точек визитов; участок, который не сошёлся с точками дальше LEG_SLACK_KM, прямой."""
    cuts = [0]
    for place in places[1:-1]:
        cuts.append(min(range(cuts[-1], len(line)), key=lambda index: haversine_km(place, line[index])))
    cuts.append(len(line) - 1)
    legs: list[Line] = []
    for index, (start, finish) in enumerate(itertools.pairwise(places)):
        left, right = cuts[index], cuts[index + 1]
        slack_km = max(haversine_km(start, line[left]), haversine_km(finish, line[right]))
        fits = right > left and slack_km <= LEG_SLACK_KM
        inner = tuple((float(lat), float(lon)) for lat, lon in line[left + 1 : right]) if fits else ()
        legs.append((tuple(start), *inner, tuple(finish)))
    return legs


def haversine_km(a: Sequence[float], b: Sequence[float]) -> float:
    """Километры по прямой между точками (широта, долгота)."""
    phi1, phi2 = math.radians(a[0]), math.radians(b[0])
    dphi, dlambda = phi2 - phi1, math.radians(b[1] - a[1])
    h = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(h))

