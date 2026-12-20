"""Внешняя геометрия маршрутов для карты."""

from __future__ import annotations

import hashlib
import itertools
import json
import logging
import math
import threading
import time
from collections.abc import Sequence
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import numpy as np

from planner.kernel.api import Cancel, Line

OSRM_PROFILE = "driving"
MAX_WAYPOINTS = 25
LEG_SLACK_KM = 0.5
EARTH_RADIUS_KM = 6371.0088
SERVER_WORKERS = 3
REQUEST_RETRIES = 2
COOLDOWN_S = 30.0
_service_down_until: dict[tuple[Path, str], float] = {}
Place = tuple[float, float]

logger = logging.getLogger(__name__)
_server_lock = threading.Lock()
_server_slots: dict[str, threading.BoundedSemaphore] = {}
_server_retry_at: dict[str, float] = {}


def osrm_cache_key(points: list[tuple[float, float]], profile: str = OSRM_PROFILE) -> str:
    """Имя файла кэша для ответа OSRM по этим точкам."""
    payload = json.dumps(
        [[round(lat, 6), round(lon, 6)] for lat, lon in points], separators=(",", ":")
    )
    return hashlib.sha256(f"{profile}|{payload}".encode()).hexdigest()[:16]


def shape_leg_path(folder: Path, points: Sequence[Place], profile: str, key: str | None = None) -> Path:
    """Файл отрезка по профилю и направленным концам с округлением около метра."""
    mode = "car" if profile == OSRM_PROFILE else profile
    key = key or "_".join(f"{lat:.5f},{lon:.5f}" for lat, lon in points)
    return folder / mode / f"{key}.json"


def cached_shape_leg(
    points: Sequence[Place], profile: str, cache_dir: Path, shipped_dir: Path | None = None,
    *, key: str | None = None,
) -> Line | None:
    """Отрезок сначала из поставленного кэша, затем из рабочего кэша процесса."""
    folders = (shipped_dir, cache_dir / "shapes") if shipped_dir is not None else (cache_dir / "shapes",)
    for folder in folders:
        path = shape_leg_path(folder, points, profile, key)
        try:
            line = _route_shape(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
        if line is not None:
            if folder == shipped_dir:
                store_shape_leg(points, profile, line, cache_dir, key=key)
            return line
    return None


def store_shape_leg(points: Sequence[Place], profile: str, line: Line, cache_dir: Path, *, key: str | None = None) -> None:
    """Сохраняет отрезок только в явно указанный рабочий кэш."""
    path = shape_leg_path(cache_dir / "shapes", points, profile, key)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(line), encoding="utf-8")
    except OSError as exc:
        logger.warning("геометрия не сохранена в кэш %s: %s", path, exc)


def osrm_get(url: str, params: dict[str, str], timeout: float, cancel: Cancel | None = None) -> httpx.Response | None:
    """Не более SERVER_WORKERS запросов к серверу; после 429 общая пауза и две повторные попытки."""
    server = urlsplit(url).netloc
    with _server_lock:
        slots = _server_slots.setdefault(server, threading.BoundedSemaphore(SERVER_WORKERS))
    while not slots.acquire(timeout=0.1):
        if cancel is not None and cancel.is_set():
            return None
    try:
        for attempt in range(REQUEST_RETRIES + 1):
            while True:
                if cancel is not None and cancel.is_set():
                    return None
                with _server_lock:
                    delay = _server_retry_at.get(server, 0.0) - time.monotonic()
                if delay <= 0:
                    break
                time.sleep(min(delay, 0.1) if cancel is not None else delay)
            response = httpx.get(url, params=params, timeout=timeout)
            if getattr(response, "status_code", 200) != 429:
                return response
            try:
                delay = float(response.headers.get("Retry-After", 0))
            except (TypeError, ValueError):
                delay = 0.0
            delay = min(max(delay, 0.5 * 2**attempt), 10.0)
            with _server_lock:
                _server_retry_at[server] = max(_server_retry_at.get(server, 0.0), time.monotonic() + delay)
        return response
    finally:
        slots.release()


def route_payload(points: Sequence[Place], base_url: str, timeout: float) -> dict:
    """Один многоточечный запрос OSRM с геометрией каждого шага."""
    coordinates = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in points)
    url = f"{base_url.rstrip('/')}/route/v1/{OSRM_PROFILE}/{coordinates}"
    response = osrm_get(
        url,
        {"overview": "full", "geometries": "geojson", "steps": "true", "continue_straight": "false"},
        timeout,
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or payload.get("code") != "Ok" or not payload.get("routes"):
        raise ValueError("ответ без маршрута")
    return payload["routes"][0]


def payload_legs(points: Sequence[Place], route: dict) -> list[Line | None]:
    """Отрезки по шагам OSRM, при отсутствии шагов разделение общей линии у визитов."""
    result: list[Line | None] = []
    raw_legs = route.get("legs", ())
    if len(raw_legs) == len(points) - 1:
        for leg in raw_legs:
            pieces = [_route_shape(step["geometry"]["coordinates"], lon_first=True) for step in leg.get("steps", ())]
            if not pieces or any(piece is None for piece in pieces):
                break
            result.append(tuple(point for index, piece in enumerate(pieces) for point in (piece if index == 0 else piece[1:])))
        if len(result) == len(points) - 1:
            return result
    line = _route_shape(route.get("geometry", {}).get("coordinates"), lon_first=True)
    if line is None:
        return [None] * (len(points) - 1)
    return [piece if len(piece) > 2 else None for piece in split_legs(points, line)] if len(points) > 2 else [line]


def osrm_route_legs(
    points: Sequence[Place], profile: str, cache_dir: Path, *,
    shipped_dir: Path | None = None, base_url: str | None = None, timeout: float = 2.0
) -> list[Line | None]:
    """Отрезки из общего кэша; соседние пропуски одним запросом, не более 25 точек."""
    pairs = list(itertools.pairwise(points))
    service = (cache_dir, profile)
    lines = [cached_shape_leg(pair, profile, cache_dir, shipped_dir) for pair in pairs]
    server = base_url or f"https://routing.openstreetmap.de/routed-{profile}"
    index = 0
    while index < len(lines):
        if lines[index] is not None:
            index += 1
            continue
        end = index + 1
        while end < len(lines) and lines[end] is None and end - index < MAX_WAYPOINTS - 1:
            end += 1
        span = points[index : end + 1]
        if time.monotonic() < _service_down_until.get(service, 0.0):
            break
        try:
            route = route_payload(span, server, timeout)
            fetched = payload_legs(span, route)
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, AttributeError):
            fetched = [None] * (end - index)
        if all(line is None for line in fetched):
            _service_down_until[service] = time.monotonic() + COOLDOWN_S
        for offset, line in enumerate(fetched, index):
            if line is not None:
                lines[offset] = line
                store_shape_leg(pairs[offset], profile, line, cache_dir)
        index = end
    return lines


def osrm_route_shape(
    points: list[tuple[float, float]], profile: str, cache_dir: Path, shipped_dir: Path | None = None, base_url: str | None = None
) -> Line | None:
    """Целая линия из повторно используемых отрезков; ошибка любого отрезка даёт None."""
    lines = osrm_route_legs(points, profile, cache_dir, shipped_dir=shipped_dir, base_url=base_url)
    if not lines or any(line is None for line in lines):
        return None
    return tuple(point for index, line in enumerate(lines) for point in (line if index == 0 else line[1:]))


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

