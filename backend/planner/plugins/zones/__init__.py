"""Плагин zones: цена смены зоны обслуживания на переезде и возврата в уже покинутую зону."""

from __future__ import annotations

import itertools
from collections.abc import Iterator, Sequence

from pydantic import BaseModel, Field

from planner.kernel import FROZEN
from planner.kernel.api import Nodes, PluginApi, View
from planner.kernel.evaluation import Evaluation, Explanation, Metric
from planner.kernel.manifest import Manifest
from planner.kernel.messages import message
from planner.kernel.records import Day, Engineer, Order, Point
from planner.kernel.terms import LegPrice, ZoneReturn

PLUGIN = "zones"
TIER = "km"
TOPIC = "travel"
BASE_ZONE = 0
OFFICE_NODE = 0


class Settings(BaseModel):
    """Цены в метрах пробега и границы зон в км от офиса участка."""

    model_config = FROZEN

    switch_m: int = Field(default=30_000, ge=0, le=300_000)
    return_m: int = Field(default=500_000, ge=0, le=5_000_000)
    remote_km: float = Field(default=25.0, ge=0)
    cluster_km: float = Field(default=20.0, ge=0)
    outskirts_km: float = Field(default=15.0, ge=0)
    edge_km: float = Field(default=7.0, ge=0)


MANIFEST = Manifest(
    id=PLUGIN,
    version="1.0.0",
    contract="1.0",
    uses=("leg-price",),
    settings=Settings.model_json_schema(),
    fields={"day": {"office": {"type": "object"}}},
    i18n=PLUGIN,
)


def register(api: PluginApi) -> None:
    """Вклады плагина."""
    api.add("objective", objective)
    api.add("metrics", metrics)
    api.add("explanations", explanations)


def objective(view: View, nodes: Nodes) -> Iterator[LegPrice | ZoneReturn]:
    """Смена зоны на отрезке и возврат в зону; движку без возврата база его снимает с заметкой; одна зона: ничего."""
    settings = Settings.model_validate(view.settings)
    zone = zones_of(view, nodes, settings)
    if len(set(zone)) < 2:
        return
    yield LegPrice(TIER, tuple(tuple(settings.switch_m * (a != b) for b in zone) for a in zone))
    yield ZoneReturn(zone, TIER, settings.return_m)


def metrics(evaluation: Evaluation, view: View) -> Iterator[Metric]:
    """Смены зоны и возвраты в покинутую зону по всем маршрутам, за которые платит цена."""
    counted = zone_counts(evaluation, view).values()
    switches = sum(switches for switches, _ in counted)
    returns = sum(returns for _, returns in counted)
    yield Metric(f"{PLUGIN}.switches", switches, message(PLUGIN, "metric.switches"), "lower", "count")
    yield Metric(f"{PLUGIN}.returns", returns, message(PLUGIN, "metric.returns"), "lower", "count")


def explanations(evaluation: Evaluation, view: View) -> Iterator[Explanation]:
    """Строки маршрута: сколько раз инженер меняет зону и возвращается в покинутую."""
    for engineer_id, (switches, returns) in zone_counts(evaluation, view).items():
        if switches:
            yield Explanation(message(PLUGIN, "explain.switches", count=switches), engineer_id=engineer_id, topic=TOPIC)
        if returns:
            yield Explanation(message(PLUGIN, "explain.return", count=returns), engineer_id=engineer_id, topic=TOPIC)


def zone_counts(evaluation: Evaluation, view: View) -> dict[str, tuple[int, int]]:
    """Смены и возвраты на пути от старта по новым визитам, по зонам сборки, как их считает валидатор."""
    instance = view.instance()
    if instance.zone_return is None:
        return {}
    zone = instance.zone_return.zone_of_node
    start = {spec.id: spec.start_node for spec in instance.routes}
    node = {spec.id: spec.node for spec in instance.orders}
    counts: dict[str, tuple[int, int]] = {}
    for engineer_id, route in evaluation.routes.items():
        visits = [node[visit.order_id] for visit in route.visits if not visit.frozen and visit.order_id in node]
        if engineer_id in start and visits:
            runs = [key for key, _ in itertools.groupby(zone[index] for index in (start[engineer_id], *visits))]
            counts[engineer_id] = (len(runs) - 1, len(runs) - len(set(runs)))
    return counts


def zones_of(view: View, nodes: Nodes, settings: Settings) -> tuple[int, ...]:
    """Зона каждого узла сборки по всем точкам дня, как на первом этапе; без офиса или переезда пусто."""
    office = office_of(view)
    mode = "car" if "car" in nodes.travel else next(iter(nodes.travel), None)
    places = tuple(dict.fromkeys((office, *nodes.points, *day_points(view)))) if office and mode else ()
    matrix = view.travel(mode, places) if places else None
    if matrix is None:
        return ()
    zone = dict(zip(places, split_into_zones(matrix.distance_m, settings)))
    return tuple(zone[point] for point in nodes.points)


def day_points(view: View) -> Iterator[Point]:
    """Точки всех заявок и стартов дня: заявка, ушедшая из пула, и уехавший инженер не делят зону надвое."""
    yield from (order.point for order in view.all(Order) if order.point is not None)
    starts = (view.start_point(engineer) for engineer in view.all(Engineer))
    yield from (start.point for start in starts if start is not None)


def office_of(view: View) -> Point | None:
    """Офис участка из полей дня; без числовых координат в пределах Земли None."""
    today = view.get(Day, view.day.day_id)
    raw = today.fields.get("office") if today else None
    try:
        lat, lon = float(raw["lat"]), float(raw["lon"])
    except (KeyError, TypeError, ValueError):
        return None
    return Point(lat, lon) if -90 <= lat <= 90 and -180 <= lon <= 180 else None


def split_into_zones(distance_m: Sequence[Sequence[int]], settings: Settings) -> list[int]:
    """Нулевая зона это окрестность офиса (узел 0), остальные это удалённые кластеры, как на первом этапе."""
    from_office_km = [metres / 1000 for metres in distance_m[OFFICE_NODE]]
    remote = [node for node, km in enumerate(from_office_km) if km > settings.remote_km]
    zones = [BASE_ZONE] * len(from_office_km)
    if not remote:
        return zones
    parent = {node: node for node in remote}

    def root_of(node: int) -> int:
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for position, left in enumerate(remote):
        for right in remote[position + 1 :]:
            if distance_m[left][right] / 1000 <= settings.cluster_km:
                parent[root_of(left)] = root_of(right)
    numbers: dict[int, int] = {}
    for node in remote:
        zones[node] = numbers.setdefault(root_of(node), len(numbers) + 1)
    for node, km in enumerate(from_office_km):
        if zones[node] != BASE_ZONE or km <= settings.outskirts_km:
            continue
        nearest = min(remote, key=lambda other: distance_m[node][other])
        if distance_m[node][nearest] / 1000 <= settings.edge_km:
            zones[node] = zones[nearest]
    return zones
