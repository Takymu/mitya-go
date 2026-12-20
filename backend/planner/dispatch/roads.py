"""Routing for a shift. A missing shape is never replaced with a straight line."""
from __future__ import annotations

import gzip
import json
import os
from dataclasses import dataclass
from functools import lru_cache
from threading import Event

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components, dijkstra
from scipy.spatial import cKDTree

from planner.core.models import Transport
from planner.core.travel import PROFILES, TravelModel
from planner.kernel.api import Line
from planner.kernel.route_geometry import haversine_km, osrm_route_legs
from planner.kernel.vocabulary import TravelMatrix
from planner.paths import DATA_DIR, RUNTIME_DIR
from planner.plugins.travel_roads.roads import MAX_TABLE_POINTS, Roads, square, whole

DATA = DATA_DIR / "mityago"
COORDINATE_SCALE = np.array([111_195., 63_780.])  # local metres per degree at 55°N
SNAP_M = 250
BITS = {"car": 1, "bike": 2, "foot": 4}
Coord = tuple[float, float]


@lru_cache(maxsize=3)
def bundled(mode: str):
    """Directional OSRM geometries and distances, keyed by coordinates, never job ids."""
    path = DATA / f"osrm-{mode}.json.gz"
    if not path.exists():
        return {}
    with gzip.open(path) as file:
        data = json.load(file)
    if data["mode"] != mode:
        raise ValueError("Неверный профиль данных OSRM")
    points = [tuple(p) for p in data["places"]]
    result = {}
    for i, j, metres, seconds, encoded in data["legs"]:
        coords = np.array(encoded, dtype=np.int32).reshape(-1, 2).cumsum(axis=0) / 1e6
        result[points[i], points[j]] = (metres, tuple(map(tuple, coords.tolist())))
    return result


@dataclass
class Streets:
    points: np.ndarray
    graph: csr_matrix
    tree: cKDTree
    last: tuple[np.ndarray, np.ndarray] | None = None

    def snap(self, coords):
        gap, index = self.tree.query(np.asarray(coords) * COORDINATE_SCALE)
        return np.where(gap <= SNAP_M, index, -1)

    def distances(self, places):
        """Sparse shortest paths, with bounded scratch space even for a big shift."""
        nodes = self.snap(places)
        valid = np.flatnonzero(nodes >= 0)
        weights = np.full((len(nodes), len(nodes)), np.inf)
        # A new call usually adds a single location. Reuse unchanged pairs,
        # then run one forward and one reverse search per new road vertex.
        snapshot = self.last
        previous = {node: i for i, node in enumerate(snapshot[0])} if snapshot else {}
        reused = np.array([i for i in valid if nodes[i] in previous], dtype=int)
        if snapshot and len(reused):
            old = [previous[nodes[i]] for i in reused]
            weights[np.ix_(reused, reused)] = snapshot[1][np.ix_(old, old)]
        fresh = np.setdiff1d(valid, reused)
        reverse = self.graph.T.tocsr() if 0 < len(fresh) < len(reused) else None
        sources = fresh if reverse is not None else valid if len(fresh) else []
        for start in range(0, len(sources), 8):
            rows = sources[start:start+8]
            paths = dijkstra(self.graph, directed=True, indices=nodes[rows])
            weights[np.ix_(rows, valid)] = paths[:, nodes[valid]]
            if reverse is not None:
                backward = dijkstra(reverse, directed=True, indices=nodes[rows])
                weights[np.ix_(reused, rows)] = backward[:, nodes[reused]].T
        self.last = nodes, weights
        return weights

    def line(self, a, b, distance):
        source, target = self.snap((a, b))
        if min(source, target) < 0:
            return None
        if source == target:
            return ()
        lengths, previous = dijkstra(self.graph, directed=True, indices=source, limit=distance + 2,
                                     return_predecessors=True)
        if not np.isfinite(lengths[target]):
            return None
        path = [target]
        while path[-1] != source:
            path.append(previous[path[-1]])
        return tuple(map(tuple, self.points[path[::-1]].tolist()))


@lru_cache(maxsize=3)
def network(mode: str) -> Streets | None:
    file = DATA / "streets.npz"
    if not file.exists():
        return None
    with np.load(file, allow_pickle=False) as data:
        points = data["nodes"].T / 1e6
        edges = data["edges"]
    a, b = edges[:2, edges[2] & BITS[mode] != 0]
    # Shared way segments in OSM must not be added up when constructing CSR.
    pairs = np.unique(a.astype(np.int64) * len(points) + b)
    a, b = np.divmod(pairs, len(points))
    lengths = np.linalg.norm((points[a] - points[b]) * COORDINATE_SCALE, axis=1)
    graph = csr_matrix((lengths, (a, b)), shape=(len(points), len(points)))
    _, component = connected_components(graph, directed=True, connection="strong")
    # Snap to the connected city network rather than a nearby isolated courtyard.
    keep = component == np.bincount(component).argmax()
    return Streets(points[keep], graph[keep][:, keep], cKDTree(points[keep] * COORDINATE_SCALE))


def endpoint(mode):
    source = os.environ.get(f"MITYA_OSRM_{mode.upper()}_URL")
    if mode == "car" and not source:
        source = os.environ.get("OSRM_URL")
    return (source or "").rstrip("/")


@lru_cache(maxsize=12)
def provider(mode, server):
    from hashlib import sha256
    namespace = sha256(server.encode()).hexdigest()[:16]
    return Roads(server, RUNTIME_DIR / "dispatch-routes" / mode / namespace)


@lru_cache(maxsize=1024)
def _line(mode: str, a: Coord, b: Coord, source: str, metres: int, server: str) -> Line | None:
    if a == b:
        return ()
    if source == "osrm":
        return bundled(mode)[a, b][1]
    if source == "server":
        # Reuse LCT's directed, profile-specific OSRM shape cache. Only contact
        # an explicitly configured router, even for an imported test shift.
        line = osrm_route_legs((a, b), mode, provider(mode, server).cache_dir,
                               base_url=server, timeout=1.5)[0]
        if line and max(haversine_km(a, line[0]), haversine_km(b, line[-1])) <= SNAP_M / 1000:
            return line
    if source == "local" and (roads := network(mode)) is not None:
        return roads.line(a, b, metres)
    return None


@dataclass(frozen=True)
class RouteTable:
    mode: str
    server: str
    points: tuple[Coord, ...]
    sources: np.ndarray
    matrix: TravelMatrix

    def leg(self, i: int, j: int):
        source = str(self.sources[i, j])
        distance = self.matrix.distance_m[i][j]
        shape = _line(self.mode, self.points[i], self.points[j], source, distance, self.server)
        if source == "server" and shape is None and (roads := network(self.mode)) is not None:
            shape = roads.line(self.points[i], self.points[j], np.inf)
            source = "local" if shape else "estimate"
        return dict(points=shape, source=source, metres=distance, minutes=self.matrix.time_min[i][j])


@lru_cache(maxsize=8)
def table(mode: str, places: tuple[Coord, ...], server: str) -> RouteTable:
    """The solver and map read the same directed pairs, also after a manual move."""
    coords = tuple(dict.fromkeys(places))
    positions = {point: n for n, point in enumerate(coords)}
    indices = [positions[point] for point in places]
    n = len(coords)
    distances = np.full((n, n), np.nan)
    sources = np.full((n, n), "estimate", dtype="U8")
    prepared = bundled(mode)
    for (a, b), (metres, _) in prepared.items():
        i, j = positions.get(a), positions.get(b)
        if i is not None and j is not None:
            distances[i, j], sources[i, j] = metres, "osrm"
    np.fill_diagonal(distances, 0)
    np.fill_diagonal(sources, "same")
    if server and n <= MAX_TABLE_POINTS and np.isnan(distances).any():
        result = provider(mode, server).request(server, "table", coords, {"annotations": "distance"}, 1.5, Event())
        remote = square(result.get("distances"), n) if result else None
        if remote is not None:
            mask = np.isnan(distances)
            distances[mask], sources[mask] = remote[mask], "server"
    if np.isnan(distances).any() and (roads := network(mode)) is not None:
        routed = roads.distances(coords)
        mask = np.isnan(distances) & np.isfinite(routed)
        distances[mask], sources[mask] = routed[mask], "local"
    if np.isnan(distances).any():
        mask = np.isnan(distances)
        distances[mask] = TravelModel(list(coords)).distance_m()[mask]
    # Keep LCT's transport-specific speeds and start/parking overhead. These
    # are estimates, not live traffic data or OSRM's free-flow duration.
    profile = PROFILES[Transport(mode)]
    times = np.array([profile.minutes(m / 1000) for m in distances.flat]).reshape(n, n)
    ix = np.ix_(indices, indices)
    return RouteTable(mode, server, places, sources[ix],
                      TravelMatrix(distance_m=whole(distances[ix]), time_min=whole(times[ix])))
