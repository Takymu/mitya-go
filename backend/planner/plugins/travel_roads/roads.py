"""Дороги для машины: расстояния OSRM или прямая с поправкой на извилистость, профиль скоростей и линии отрезков."""

from __future__ import annotations

import hashlib
import itertools
import json
import logging
import math
import threading
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any
from weakref import WeakKeyDictionary

import httpx
import numpy as np

from planner.kernel.api import Cancel, Line, View
from planner.kernel.messages import Message, message
from planner.kernel.records import Point
from planner.kernel.route_geometry import SERVER_WORKERS, cached_shape_leg, osrm_get, payload_legs, store_shape_leg
from planner.kernel.vocabulary import TravelMatrix

PLUGIN = "travel-roads"
CAR = "car"
PUBLIC_OSRM = "https://router.project-osrm.org"
OSRM_PROFILE = "driving"
MAX_TABLE_POINTS = 100
MAX_WAYPOINTS = 25
TABLE_TIMEOUT_S = 60.0
ROUTE_TIMEOUT_S = 25.0
COOLDOWN_S = 30.0
CANCEL_POLL_S = 0.1
CACHE_FILES = 1000
LEG_SLACK_KM = 0.5
EARTH_RADIUS_KM = 6371.0088
DETOUR_CALIBRATION = ((0.5, 1.74), (2.0, 1.61), (6.0, 1.48), (20.0, 1.25), (60.0, 1.19))
LOG_KM = np.log10([km for km, _ in DETOUR_CALIBRATION])
FACTORS = np.array([factor for _, factor in DETOUR_CALIBRATION])
CAR_OVERHEAD_MIN = 5.0
CAR_SEGMENTS = ((3.0, 18.0), (10.0, 28.0), (30.0, 45.0), (math.inf, 65.0))

Place = tuple[float, float]

logger = logging.getLogger(__name__)
_fetch_slots = threading.BoundedSemaphore(SERVER_WORKERS)


class Roads:
    """Поставщик travel-time:car; после сбоя сети OSRM не спрашивается COOLDOWN_S секунд."""

    def __init__(self, osrm_url: str, cache_dir: Path, shipped_dir: Path | None = None, shape_url: str = "") -> None:
        self.osrm_url = osrm_url.rstrip("/")
        self.shape_url = shape_url.rstrip("/")
        self.cache_dir = cache_dir
        self.shipped_dir = shipped_dir
        self.down_until = 0.0
        self.noted: WeakKeyDictionary[Cancel, list[Message]] = WeakKeyDictionary()
        self.fallen: WeakKeyDictionary[Cancel, set[str]] = WeakKeyDictionary()

    def matrix(self, points: Sequence[Point], view: View) -> TravelMatrix:
        """Минуты по профилю машины и метры по дорогам OSRM, без него по прямой с поправкой на извилистость."""
        places = [(point.lat, point.lon) for point in points]
        unique = tuple(dict.fromkeys(places))
        positions = {place: index for index, place in enumerate(unique)}
        indices = [positions[place] for place in places]
        km = self.road_km(unique, view) if self.osrm_url and len(unique) > 1 else None
        if km is not None:
            km = km[np.ix_(indices, indices)]
        if km is None:
            km = straight_road_km(places)
        overhead = 0.0 if view.provided(f"arrival:{CAR}") else CAR_OVERHEAD_MIN
        minutes = np.array([car_minutes(float(value), overhead) for value in km.ravel()]).reshape(km.shape)
        return TravelMatrix(time_min=whole(minutes), distance_m=whole(km * 1000.0))

    def road_km(self, places: Sequence[Place], view: View) -> np.ndarray | None:
        """Километры по дорогам из кэша или таблицы OSRM; без ответа заметка и None до конца расчёта."""
        if len(places) > MAX_TABLE_POINTS:
            self.note(view, message(PLUGIN, "too-many-points", points=len(places), limit=MAX_TABLE_POINTS))
            return None
        key = cache_key(self.osrm_url, places)
        fallen = self.fallen.setdefault(view.cancel, set())
        if key in fallen:
            return None
        cached = self.cache_dir / "table" / f"{key}.json"
        metres = square(read_json(cached), len(places))
        if metres is None:
            params = {"annotations": "distance"}
            payload = self.request(self.osrm_url, "table", places, params, TABLE_TIMEOUT_S, view.cancel)
            metres = square(payload.get("distances"), len(places)) if payload else None
            if metres is None:
                fallen.add(key)
                self.note(view, message(PLUGIN, "fallback"))
                return None
            write_json(cached, metres.tolist())
        km = metres / 1000.0
        np.fill_diagonal(km, 0.0)
        return km

    def note(self, view: View, note: Message) -> None:
        """Заметка один раз за расчёт: база собирает матрицу несколько раз, у расчёта один флаг отмены."""
        noted = self.noted.setdefault(view.cancel, [])
        if note not in noted:
            noted.append(note)
            view.note(note)

    def request(
        self,
        base_url: str,
        service: str,
        places: Sequence[Place],
        params: dict[str, str],
        timeout_s: float,
        cancel: Cancel,
    ) -> dict[str, Any] | None:
        """Ответ OSRM с кодом Ok или None; пауза запросов только после сбоя сети, 5xx и 429, отказ 4xx её не ставит."""
        if cancel.is_set() or time.monotonic() < self.down_until:
            return None
        coordinates = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in places)
        url = f"{base_url}/{service}/v1/{OSRM_PROFILE}/{coordinates}"
        response = fetched(url, params, timeout_s, cancel)
        if response is None:
            return None
        if isinstance(response, Exception):
            return self.rest(service, type(response).__name__)
        if response.is_server_error or response.status_code == httpx.codes.TOO_MANY_REQUESTS:
            return self.rest(service, f"HTTP {response.status_code}")
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if not isinstance(payload, dict) or payload.get("code") != "Ok":
            logger.warning("OSRM %s отказал: HTTP %s, %s", service, response.status_code, str(payload)[:200])
            return None
        return payload

    def rest(self, service: str, reason: str) -> None:
        """Пауза запросов на COOLDOWN_S; в журнал служба и причина без адреса: в нём пароль и точки дня."""
        logger.warning("OSRM %s не ответил: %s", service, reason)
        self.down_until = time.monotonic() + COOLDOWN_S

    def path(self, points: Sequence[Point], view: View) -> Sequence[Line | None] | None:
        """Линии отрезков [широта, долгота] из кэша по отрезку, недостающие от OSRM; без линии None, база рисует прямую."""
        places = [(point.lat, point.lon) for point in points]
        server = self.osrm_url or self.shape_url or PUBLIC_OSRM
        pairs = list(itertools.pairwise(places))
        files = [self.cache_dir / "leg" / f"{cache_key(server, leg)}.json" for leg in pairs]
        keys = [None if server == PUBLIC_OSRM else file.stem for file in files]
        lines = [
            cached_shape_leg(pair, CAR, self.cache_dir, self.shipped_dir, key=key) or line_of(read_json(file))
            for pair, file, key in zip(pairs, files, keys)
        ]
        for run in gaps(lines):
            span = places[run[0] : run[-1] + 2]
            params = {"overview": "full", "geometries": "geojson", "steps": "true", "continue_straight": "false"}
            payload = self.request(server, "route", span, params, ROUTE_TIMEOUT_S, view.cancel)
            try:
                fetched_legs = payload_legs(span, payload["routes"][0]) if payload else ()
            except (ValueError, KeyError, IndexError, TypeError, AttributeError):
                fetched_legs = ()
            for index, leg in zip(run, fetched_legs):
                if leg is not None:
                    lines[index] = leg
                    store_shape_leg(pairs[index], CAR, leg, self.cache_dir, key=keys[index])
        return lines


def gaps(lines: Sequence[Line | None]) -> list[list[int]]:
    """Номера отрезков без линии: соседние в одном запросе, не больше MAX_WAYPOINTS точек на запрос."""
    runs: list[list[int]] = []
    for index, line in enumerate(lines):
        if line is not None:
            continue
        if runs and runs[-1][-1] == index - 1 and len(runs[-1]) < MAX_WAYPOINTS - 1:
            runs[-1].append(index)
        else:
            runs.append([index])
    return runs


def describe(args: Mapping[str, Any], view: View) -> str:
    """Справка о модели машины: надбавка, скорости по участкам пути и коэффициенты извилистости."""
    overhead = 0.0 if view.provided(f"arrival:{CAR}") else CAR_OVERHEAD_MIN
    factors = tuple(f"{km:g}: {factor:g}" for km, factor in DETOUR_CALIBRATION)
    text = message(PLUGIN, "describe", overhead=f"{overhead:g}", speeds=speeds(CAR_SEGMENTS), factors=factors)
    return view.text(text)


def speeds(segments: Sequence[tuple[float, float]]) -> tuple[str, ...]:
    """Участки пути «от-до км: км/ч», у последнего нет верхней границы."""
    bounds = (0.0, *(upto for upto, _ in segments))
    return tuple(
        f"{low:g}+: {speed:g}" if math.isinf(upto) else f"{low:g}-{upto:g}: {speed:g}"
        for low, (upto, speed) in zip(bounds, segments)
    )


def fetched(url: str, params: dict[str, str], timeout_s: float, cancel: Cancel) -> httpx.Response | Exception | None:
    """Ответ или ошибка httpx.get из фонового потока; отмена расчёта даёт None, не дожидаясь ответа."""
    while not cancel.is_set():
        if _fetch_slots.acquire(timeout=CANCEL_POLL_S):
            break
    else:
        return None
    answer: list[httpx.Response | Exception | None] = []

    def fetch() -> None:
        try:
            answer.append(get(url, params, timeout_s, cancel))
        finally:
            _fetch_slots.release()

    worker = threading.Thread(target=fetch, daemon=True)
    worker.start()
    while worker.is_alive():
        if cancel.is_set():
            return None
        worker.join(CANCEL_POLL_S)
    return answer[0]


def get(url: str, params: dict[str, str], timeout_s: float, cancel: Cancel) -> httpx.Response | Exception | None:
    """httpx.get, исключение возвращается значением."""
    try:
        return osrm_get(url, params, timeout_s, cancel)
    except Exception as exc:
        return exc


def car_minutes(distance_km: float, overhead_min: float) -> float:
    """Минуты на машине: надбавка и скорость по участкам пути, как профиль CAR первого этапа."""
    if distance_km <= 0:
        return 0.0
    total, remaining, previous = overhead_min, distance_km, 0.0
    for upto_km, speed_kmh in CAR_SEGMENTS:
        span = min(remaining, upto_km - previous)
        if span > 0:
            total += span / speed_kmh * 60.0
            remaining -= span
        previous = upto_km
        if remaining <= 0:
            break
    return total


def straight_road_km(places: Sequence[Place]) -> np.ndarray:
    """Километры по прямой, умноженные на коэффициент извилистости; на диагонали ноль."""
    lat = np.radians(np.array([place[0] for place in places], dtype=float))
    lon = np.radians(np.array([place[1] for place in places], dtype=float))
    dlat = lat[:, None] - lat[None, :]
    dlon = lon[:, None] - lon[None, :]
    h = np.sin(dlat / 2) ** 2 + np.cos(lat)[:, None] * np.cos(lat)[None, :] * np.sin(dlon / 2) ** 2
    straight = 2 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(np.clip(h, 0.0, 1.0)))
    km = straight * np.interp(np.log10(np.maximum(straight, 1e-6)), LOG_KM, FACTORS)
    np.fill_diagonal(km, 0.0)
    return km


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


def whole(values: np.ndarray) -> tuple[tuple[int, ...], ...]:
    """Матрица целых, округление как у первого этапа (np.rint)."""
    return tuple(map(tuple, np.rint(values).astype(np.int64).tolist()))


def square(raw: Any, size: int) -> np.ndarray | None:
    """Матрица size x size из конечных неотрицательных чисел или None."""
    try:
        values = np.array(raw, dtype=float)
    except (TypeError, ValueError):
        return None
    fits = values.shape == (size, size) and np.isfinite(values).all() and (values >= 0).all()
    return values if fits else None


def line_of(raw: Any, lon_first: bool = False) -> Line | None:
    """Линия [широта, долгота] от двух точек, все координаты числа в пределах Земли; иначе None."""
    try:
        values = np.array(raw, dtype=float)
    except (TypeError, ValueError):
        return None
    if values.ndim != 2 or values.shape[1] != 2 or len(values) < 2:
        return None
    values = values[:, ::-1] if lon_first else values
    return tuple((lat, lon) for lat, lon in values.tolist()) if (np.abs(values) <= (90.0, 180.0)).all() else None


def cache_key(server: str, places: Sequence[Place]) -> str:
    """Имя файла кэша по серверу OSRM и точкам: ответ другого сервера не берётся."""
    payload = json.dumps([[round(lat, 6), round(lon, 6)] for lat, lon in places], separators=(",", ":"))
    return hashlib.sha256(f"{server}|{OSRM_PROFILE}|{payload}".encode()).hexdigest()[:16]


def read_json(path: Path) -> Any:
    """Содержимое файла кэша; нет файла или он испорчен: None."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def write_json(path: Path, value: Any) -> None:
    """Ответ в кэш, старые файлы папки сверх CACHE_FILES удаляются; ошибка диска только в журнал, расчёт идёт дальше."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")
        others = [file for file in path.parent.glob("*.json") if file != path]
        for old in sorted(others, key=lambda file: file.stat().st_mtime)[: max(len(others) - CACHE_FILES + 1, 0)]:
            old.unlink(missing_ok=True)
    except OSError as exc:
        logger.warning("кэш OSRM %s не сохранён: %s", path, exc)
