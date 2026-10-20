"""Частотный граф общественного транспорта: время в пути между точками и участки поездки для карты."""

from __future__ import annotations

import functools
import gzip
import json
import math
import os
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from itertools import repeat
from multiprocessing import get_context
from pathlib import Path

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree

FILES = ("metro.json.gz", "ground.json.gz")
EARTH_RADIUS_KM = 6371.0088
DETOUR_CALIBRATION = ((0.5, 1.74), (2.0, 1.61), (6.0, 1.48), (20.0, 1.25), (60.0, 1.19))
CALIBRATION_LOG_KM = np.log10([km for km, _ in DETOUR_CALIBRATION])
CALIBRATION_FACTOR = np.array([factor for _, factor in DETOUR_CALIBRATION])
FOOT_KMH = 4.5
ACCESS_KM = 1.2
STOP_WALK_KM = 0.4
ENTRY_MIN = 3.0
EXIT_MIN = 2.0
TRANSFER_EXTRA_MIN = 1.0
GROUND_WAIT_CAP_MIN = 10.0
METRO_HEADWAY_MIN = {"12": 6.0, "14": 6.0, "16": 6.0, "17": 6.0, "D1": 10.0, "D2": 10.0, "D3": 12.0, "D4": 10.0}
METRO_DEFAULT_HEADWAY_MIN = 3.0
RAIL_MODES = ("metro", "mcd")
GROUND_COLOR = {"bus": "#2f6fb0", "tram": "#c0392b"}
MIN_EDGE_MIN = 1e-3
SOURCES_PER_BATCH = 64
PARALLEL_FROM_POINTS = 300
WORKERS = min(4, os.cpu_count() or 1)

WALK, HALL, RIDE = 0, 1, 2


def detour_factor(straight_km):
    """Коэффициент извилистости для расстояния по прямой, калибровка первого этапа."""
    safe = np.maximum(np.asarray(straight_km, dtype=float), 1e-6)
    return np.interp(np.log10(safe), CALIBRATION_LOG_KM, CALIBRATION_FACTOR)


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Расстояние по дуге большого круга в километрах."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dlambda = math.radians(lon2 - lon1)
    h = math.sin((phi2 - phi1) / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(h))


def haversine_matrix(points) -> np.ndarray:
    """Попарные расстояния по дуге большого круга в километрах."""
    coords = np.radians(np.asarray(points, dtype=float).reshape(-1, 2))
    lat, lon = coords[:, 0], coords[:, 1]
    dlat = lat[:, None] - lat[None, :]
    dlon = lon[:, None] - lon[None, :]
    h = np.sin(dlat / 2) ** 2 + np.cos(lat)[:, None] * np.cos(lat)[None, :] * np.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(np.clip(h, 0.0, 1.0)))


def walk_minutes(straight_km):
    """Пешком тем же законом, что у пеших инженеров: прямая с коэффициентом извилистости."""
    return np.asarray(straight_km) * detour_factor(straight_km) / FOOT_KMH * 60.0


def to_xyz(points) -> np.ndarray:
    """Точки на сфере в километрах: хорда почти равна дуге на пеших расстояниях."""
    coords = np.radians(np.asarray(points, dtype=float).reshape(-1, 2))
    lat, lon = coords[:, 0], coords[:, 1]
    return np.c_[np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)] * EARTH_RADIUS_KM


def cumulative_km(coords: np.ndarray) -> np.ndarray:
    steps = np.linalg.norm(np.diff(to_xyz(coords), axis=0), axis=1)
    return np.concatenate([[0.0], np.cumsum(steps)])


@dataclass(frozen=True)
class Pattern:
    """Вариант маршрута: линия, интервал, остановки по порядку, минуты от первой и форма пути."""

    mode: str
    line: str
    color: str
    headway_min: float
    stops: tuple[str, ...]
    names: tuple[str, ...]
    coords: np.ndarray
    minutes: np.ndarray
    shape: np.ndarray
    shape_km: np.ndarray
    stop_km: np.ndarray
    path_source: str = "line"

    @property
    def ring(self) -> bool:
        """Кольцо: последняя остановка совпадает с первой."""
        return len(self.stops) > 2 and self.stops[0] == self.stops[-1]

    def slice(self, start: int, end: int) -> list[tuple[float, float]]:
        """Ломаная формы пути между двумя остановками в направлении движения."""
        low, high = sorted((self.stop_km[start], self.stop_km[end]))
        inside = (self.shape_km > low) & (self.shape_km < high)
        ends = [np.interp(km, self.shape_km, axis) for km in (low, high) for axis in self.shape.T]
        line = np.vstack([ends[:2], self.shape[inside], ends[2:]])
        line = line if self.stop_km[start] <= self.stop_km[end] else line[::-1]
        return [(float(lat), float(lon)) for lat, lon in line]


@dataclass(frozen=True)
class Leg:
    """Участок поездки: пешком или на линии, с ожиданием и ломаной для карты."""

    mode: str
    minutes: float
    path: list[tuple[float, float]]
    wait_min: float = 0.0
    line: str = ""
    color: str = ""
    board: str = ""
    alight: str = ""
    path_source: str = "estimated"


@dataclass(frozen=True)
class Builder:
    """Узлы и рёбра графа по мере чтения данных."""

    lat: list[float] = field(default_factory=list)
    lon: list[float] = field(default_factory=list)
    kind: list[int] = field(default_factory=list)
    pattern: list[int] = field(default_factory=list)
    position: list[int] = field(default_factory=list)
    edges: list[tuple[int, int, float]] = field(default_factory=list)

    def node(self, kind: int, lat: float, lon: float, pattern: int = -1, position: int = -1) -> int:
        self.lat.append(lat)
        self.lon.append(lon)
        self.kind.append(kind)
        self.pattern.append(pattern)
        self.position.append(position)
        return len(self.kind) - 1

    def edge(self, start: int, end: int, minutes: float) -> None:
        self.edges.append((start, end, minutes))


class Network:
    """Граф: пешие узлы (остановки и выходы метро), залы станций и узлы рейсов на остановках."""

    def __init__(self, metro: dict, ground: dict) -> None:
        self.patterns: list[Pattern] = []
        builder = Builder()
        self._add_metro(builder, metro)
        self._add_ground(builder, ground)
        self.lat, self.lon = np.array(builder.lat), np.array(builder.lon)
        self.kind = np.array(builder.kind, dtype=np.int8)
        self.pattern_of = np.array(builder.pattern, dtype=np.int32)
        self.position = np.array(builder.position, dtype=np.int32)
        self.size = len(self.kind)
        self.walk_nodes = np.flatnonzero(self.kind == WALK)
        self.walk_xyz = to_xyz(np.c_[self.lat[self.walk_nodes], self.lon[self.walk_nodes]])
        self.walk_tree = cKDTree(self.walk_xyz)
        self._add_walk_links(builder)
        self.edges = _cheapest(builder.edges)

    def _add_metro(self, builder: Builder, metro: dict) -> None:
        halls = []
        for _, _, lat, lon in metro["stations"]:
            street, hall = builder.node(WALK, lat, lon), builder.node(HALL, lat, lon)
            builder.edge(street, hall, ENTRY_MIN)
            builder.edge(hall, street, EXIT_MIN)
            halls.append(hall)
        for start, end, seconds in metro["transfers"]:
            builder.edge(halls[start], halls[end], seconds / 60.0 + TRANSFER_EXTRA_MIN)
        for raw in metro["patterns"]:
            pattern = _metro_pattern(raw, metro)
            self._add_rides(builder, pattern, [halls[i] for i in raw["stations"]], both_ways=True)

    def _add_ground(self, builder: Builder, ground: dict) -> None:
        stops = [builder.node(WALK, lat, lon) for _, _, lat, lon in ground["stops"]]
        for raw in ground["patterns"]:
            pattern = _ground_pattern(raw, ground)
            self._add_rides(builder, pattern, [stops[i] for i in raw["stops"]], both_ways=False)

    def _add_rides(self, builder: Builder, pattern: Pattern, platforms: list[int], both_ways: bool) -> None:
        index = len(self.patterns)
        self.patterns.append(pattern)
        wait = pattern.headway_min / 2.0
        if pattern.mode not in RAIL_MODES:
            wait = min(wait, GROUND_WAIT_CAP_MIN)
        ring = pattern.ring
        rides = [
            builder.node(RIDE, builder.lat[platform], builder.lon[platform], index, position)
            for position, platform in enumerate(platforms[:-1] if ring else platforms)
        ]
        rides += rides[:1] if ring else []
        for platform, ride in zip(platforms, rides):
            builder.edge(platform, ride, wait)
            builder.edge(ride, platform, 0.0)
        for position, (start, end) in enumerate(zip(rides, rides[1:])):
            minutes = float(pattern.minutes[position + 1] - pattern.minutes[position])
            builder.edge(start, end, minutes)
            if both_ways:
                builder.edge(end, start, minutes)

    def _add_walk_links(self, builder: Builder) -> None:
        pairs = self.walk_tree.query_pairs(STOP_WALK_KM, output_type="ndarray")
        km = np.linalg.norm(self.walk_xyz[pairs[:, 0]] - self.walk_xyz[pairs[:, 1]], axis=1)
        for (first, second), minutes in zip(self.walk_nodes[pairs], walk_minutes(km)):
            builder.edge(int(first), int(second), float(minutes))
            builder.edge(int(second), int(first), float(minutes))

    def _graph(self, xyz: np.ndarray, near: list[list[int]]) -> csr_matrix:
        """Граф сети с отдельными входами и выходами точек запроса, без пересадок через эти точки."""
        start, end, minutes = self.edges
        point = np.repeat(np.arange(len(near)) + self.size, [len(n) for n in near])
        walk = np.concatenate([np.asarray(n, dtype=int) for n in near] + [np.empty(0, dtype=int)])
        walk_km = np.linalg.norm(xyz[point - self.size] - self.walk_xyz[walk], axis=1)
        link = np.maximum(walk_minutes(walk_km), MIN_EDGE_MIN)
        nodes = self.walk_nodes[walk]
        size = self.size + 2 * len(near)
        return csr_matrix(
            (
                np.concatenate([minutes, link, link]),
                (np.concatenate([start, point, nodes]), np.concatenate([end, nodes, point + len(near)])),
            ),
            shape=(size, size),
        )

    def _access(self, points) -> tuple[np.ndarray, list[list[int]]]:
        xyz = to_xyz(points)
        return xyz, list(self.walk_tree.query_ball_point(xyz, ACCESS_KM))

    def minutes(self, points) -> tuple[np.ndarray, np.ndarray]:
        """Минуты между точками (минимум из транспорта и пути пешком) и покрытие каждой точки."""
        xyz, near = self._access(points)
        graph = self._graph(xyz, near)
        sources = np.arange(len(near)) + self.size
        by_graph = _shortest(graph, sources, sources + len(near))
        result = np.minimum(by_graph, walk_minutes(haversine_matrix(points)))
        np.fill_diagonal(result, 0.0)
        return result, np.array([bool(n) for n in near], dtype=bool)

    def trip(self, origin: tuple[float, float], destination: tuple[float, float]) -> list[Leg] | None:
        """Участки самой быстрой поездки; None, если точка вне покрытия."""
        xyz, near = self._access([origin, destination])
        if not all(near):
            return None
        graph = self._graph(xyz, near)
        source, target = self.size, self.size + 3
        distance, previous = dijkstra(graph, indices=source, return_predecessors=True)
        on_foot = float(walk_minutes(haversine_km(*origin, *destination)))
        if on_foot <= distance[target]:
            return [Leg("walk", on_foot, [tuple(origin), tuple(destination)])]
        chain = [target]
        while chain[-1] != source:
            chain.append(int(previous[chain[-1]]))
        coords = np.vstack([np.c_[self.lat, self.lon], [origin, destination] * 2])
        return self._legs(graph, chain[::-1], coords)

    def _legs(self, graph: csr_matrix, chain: list[int], coords: np.ndarray) -> list[Leg]:
        legs: list[dict] = []
        for start, end in zip(chain, chain[1:]):
            minutes = float(graph[start, end])
            if self._is_ride(start) and self._is_ride(end):
                legs[-1] = self._extended(legs[-1], start, end, minutes)
            elif self._is_ride(end):
                legs.append(self._open_ride(end, minutes))
            elif self._is_ride(start):
                legs[-1]["alight"] = self._stop_name(start)
            elif legs and legs[-1]["mode"] == "walk":
                legs[-1]["minutes"] += minutes
                legs[-1]["path"].append(tuple(map(float, coords[end])))
            else:
                ends = [tuple(map(float, coords[start])), tuple(map(float, coords[end]))]
                legs.append({"mode": "walk", "minutes": minutes, "path": ends})
        return [Leg(**leg) for leg in legs]

    def _is_ride(self, node: int) -> bool:
        return node < self.size and self.kind[node] == RIDE

    def _stop_name(self, node: int) -> str:
        return self.patterns[self.pattern_of[node]].names[self.position[node]]

    def _open_ride(self, node: int, wait: float) -> dict:
        pattern = self.patterns[self.pattern_of[node]]
        return {
            "mode": pattern.mode,
            "minutes": 0.0,
            "wait_min": wait,
            "line": pattern.line,
            "color": pattern.color,
            "board": self._stop_name(node),
            "path": [],
            "path_source": pattern.path_source,
        }

    def _extended(self, leg: dict, start: int, end: int, minutes: float) -> dict:
        """Участок на линии, продлённый на перегон от start до end; шов кольца идёт через последнюю остановку."""
        pattern = self.patterns[self.pattern_of[start]]
        first, last = int(self.position[start]), int(self.position[end])
        if abs(first - last) > 1:
            final = len(pattern.stops) - 1
            first, last = first or final, last or final
        piece = pattern.slice(first, last)[1 if leg["path"] else 0 :]
        return {**leg, "minutes": leg["minutes"] + minutes, "path": [*leg["path"], *piece]}


def _rows(graph: csr_matrix, batch: np.ndarray, targets: np.ndarray) -> np.ndarray:
    return dijkstra(graph, indices=batch)[:, targets]


def _shortest(graph: csr_matrix, sources: np.ndarray, targets: np.ndarray) -> np.ndarray:
    """Кратчайшие пути между точками; много точек считаются в нескольких процессах."""
    batches = np.array_split(sources, max(1, -(-len(sources) // SOURCES_PER_BATCH)))
    if len(sources) < PARALLEL_FROM_POINTS or WORKERS < 2:
        return np.vstack([_rows(graph, batch, targets) for batch in batches])
    with ProcessPoolExecutor(WORKERS, mp_context=get_context("spawn")) as pool:
        return np.vstack(list(pool.map(_rows, repeat(graph), batches, repeat(targets))))


def _cheapest(edges: list[tuple[int, int, float]]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Одно ребро на пару узлов, самое дешёвое: CSR в scipy складывает дубли, а не берёт минимум."""
    start, end, minutes = (np.array(column) for column in zip(*edges))
    keep = start != end
    start, end, minutes = start[keep], end[keep], np.maximum(minutes[keep], MIN_EDGE_MIN)
    order = np.lexsort((minutes, end, start))
    start, end, minutes = start[order], end[order], minutes[order]
    first = np.r_[True, (start[1:] != start[:-1]) | (end[1:] != end[:-1])]
    return start[first], end[first], minutes[first]


def _metro_pattern(raw: dict, metro: dict) -> Pattern:
    stations = [metro["stations"][i] for i in raw["stations"]]
    line = raw["line"]
    distance_km = np.asarray(raw["dist_m"], dtype=float) / 1000.0
    shape = np.asarray(raw["shape"], dtype=float)
    return Pattern(
        mode="mcd" if line.startswith("D") else "metro",
        line=line,
        color=metro["lines"][line][1],
        headway_min=METRO_HEADWAY_MIN.get(line, METRO_DEFAULT_HEADWAY_MIN),
        stops=tuple(f"metro:{station[0]}" for station in stations),
        names=tuple(station[1] for station in stations),
        coords=np.array([station[2:] for station in stations], dtype=float),
        minutes=distance_km / raw["speed_kmh"] * 60.0,
        shape=shape,
        shape_km=cumulative_km(shape),
        stop_km=distance_km,
    )


def _ground_pattern(raw: dict, ground: dict) -> Pattern:
    stops = [ground["stops"][i] for i in raw["stops"]]
    coords = np.array([stop[2:] for stop in stops], dtype=float)
    shape = np.asarray(raw.get("shape", coords), dtype=float)
    along = cumulative_km(shape)
    stop_km = []
    position = 0
    for coord in coords:
        position += int(np.argmin(np.linalg.norm(shape[position:] - coord, axis=1)))
        stop_km.append(along[position])
    return Pattern(
        mode=raw["mode"],
        line=raw["line"],
        color=GROUND_COLOR[raw["mode"]],
        headway_min=raw["headway_min"],
        stops=tuple(f"ground:{stop[0]}" for stop in stops),
        names=tuple(stop[1] for stop in stops),
        coords=coords,
        minutes=np.concatenate([[0.0], np.cumsum(raw["run_min"])]),
        shape=shape,
        shape_km=along,
        stop_km=np.asarray(stop_km),
        path_source="line" if "shape" in raw else "estimated",
    )


def read(path: Path) -> dict:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return json.load(handle)


@functools.cache
def load(folder: Path) -> Network:
    """Граф из файлов папки данных, один раз на процесс."""
    return Network(*(read(folder / name) for name in FILES))


@functools.lru_cache(maxsize=8)
def cached_minutes(folder: Path, points: tuple[tuple[float, float], ...]) -> tuple[np.ndarray, np.ndarray]:
    """Минуты и покрытие по набору точек; последние наборы в кэше."""
    return load(folder).minutes(points)
