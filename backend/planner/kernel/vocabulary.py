"""Словарь ограничений и цели: экземпляр задачи для движков, ответ движка, поддержка и совместимость."""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator, Sequence
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from planner.kernel import FROZEN, KERNEL
from planner.kernel.messages import Message, message

VOCABULARY_VERSION = 1
MAX_ORDERS = 1000
MAX_ENGINEERS = 200

FEATURES = frozenset({
    "order-window",
    "route-window",
    "allowed",
    "extra-service",
    "forbidden-pairs",
    "capacity",
    "range",
    "sync-visit",
    "drop-price",
    "pair-price",
    "leg-price",
    "leg-price-by-mode",
    "distance-price",
    "fixed-price",
    "minute-price",
    "soft-start-lower",
    "soft-start-upper",
    "soft-route-end",
    "break",
    "load-spread",
    "zone-return",
    "first-visit",
    "initial-solution",
})

MAX_SOLUTION_BYTES = 16 * 1024 * 1024
DAY_MIN = 24 * 60
INT64_MAX = 2**63 - 1
MAX_SEED = 2**31 - 1

Amount = Annotated[int, Field(ge=0)]
Minute = Annotated[int, Field(ge=0, le=DAY_MIN)]
Matrix = tuple[tuple[Amount, ...], ...]
Price = dict[str, Amount]


class Window(BaseModel):
    """Жёсткое окно в минутах от полуночи дня, границы включены."""

    model_config = FROZEN

    start: Minute
    end: Minute


class SoftBound(BaseModel):
    """Мягкая граница: per_min за каждую минуту за границей at, в ярусе tier."""

    model_config = FROZEN

    at: Minute
    tier: str
    per_min: int = Field(ge=0)


class BreakRule(BaseModel):
    """Перерыв инженера: длительность и окно начала."""

    model_config = FROZEN

    earliest: Minute
    latest: Minute
    minutes: int = Field(gt=0)


class TravelMatrix(BaseModel):
    """Матрицы одного вида транспорта между узлами: минуты и метры."""

    model_config = FROZEN

    time_min: Matrix
    distance_m: Matrix


class OrderSpec(BaseModel):
    """Заявка в экземпляре: узел, обслуживание, окно, кто может, потребность, цены, второй визит и ранг яруса."""

    model_config = FROZEN

    id: str
    node: int = Field(ge=0)
    service_min: int = Field(ge=0)
    window: Window | None = None
    allowed: tuple[str, ...] | None = None
    demand: dict[str, int] = {}
    drop: Price = {}
    soft_lower: SoftBound | None = None
    soft_upper: SoftBound | None = None
    sync_gap_min: int | None = Field(default=None, ge=0)
    rank: int = Field(default=0, ge=0)


class RouteSpec(BaseModel):
    """Маршрут инженера в экземпляре; id это id инженера, маршрут открытый, без возврата."""

    model_config = FROZEN

    id: str
    mode: str
    start_node: int = Field(ge=0)
    window: Window | None = None
    capacity: dict[str, int] = {}
    max_distance_m: int | None = None
    break_rule: BreakRule | None = None
    fixed: Price = {}
    per_min: Price = {}
    soft_end: SoftBound | None = None
    initial_load_min: int = Field(default=0, ge=0)
    first_visit: str | None = None


class PairSpec(BaseModel):
    """Цена пары маршрут-заявка."""

    model_config = FROZEN

    route: str
    order: str
    price: Price


class ExtraSpec(BaseModel):
    """Добавочные минуты обслуживания заявки на этом маршруте."""

    model_config = FROZEN

    route: str
    order: str
    minutes: int = Field(ge=0)


class LegSpec(BaseModel):
    """Цена отрезка между узлами в ярусе; mode None значит для всех видов транспорта."""

    model_config = FROZEN

    tier: str
    matrix: Matrix
    mode: str | None = None


class ZoneSpec(BaseModel):
    """Цена каждого возврата в уже покинутую зону и зона каждого узла."""

    model_config = FROZEN

    zone_of_node: tuple[int, ...]
    price: Price


class Search(BaseModel):
    """Бюджет поиска одного расчёта."""

    model_config = FROZEN

    time_limit_s: int = Field(ge=1)
    no_improve_s: int = Field(ge=1)
    seed: int = Field(ge=0, le=MAX_SEED)


class Instance(BaseModel):
    """Собранный словарь одного расчёта; ровно этот JSON получает внешний движок."""

    model_config = FROZEN

    version: int = VOCABULARY_VERSION
    id: str
    tiers: tuple[str, ...] = ("main",)
    travel: dict[str, TravelMatrix]
    orders: tuple[OrderSpec, ...]
    routes: tuple[RouteSpec, ...]
    pairs: tuple[PairSpec, ...] = ()
    extra: tuple[ExtraSpec, ...] = ()
    forbidden_pairs: tuple[tuple[str, str], ...] = ()
    legs: tuple[LegSpec, ...] = ()
    per_m: Price = {}
    load_spread: Price = {}
    zone_return: ZoneSpec | None = None
    initial: dict[str, tuple[str, ...]] = {}
    search: Search


class Solution(BaseModel):
    """Ответ движка: порядок заявок на маршрутах; заявка вне маршрутов не поставлена в этом расчёте."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    version: int = VOCABULARY_VERSION
    instance_id: str
    routes: dict[str, tuple[str, ...]]
    cost: int | None = None
    stats: dict[str, str | int | float | bool] = {}


class Limits(BaseModel):
    """Пределы движка; None значит без предела, у total и цен предел int64; prices задаёт предел цены пункта."""

    model_config = FROZEN

    routes: int | None = None
    orders: int | None = None
    nodes: int | None = None
    kinds: int | None = None
    zones: int | None = None
    total: int | None = None
    price: int | None = None
    prices: dict[str, int] = {}


class Supports(BaseModel):
    """Что умеет движок: пункты словаря и пределы."""

    model_config = FROZEN

    features: frozenset[str]
    limits: Limits = Limits()


def incompatibility(plugin_id: str, uses: Iterable[str], engine_id: str, supports: Supports) -> Message | None:
    """Причина выключить плагин для этого движка или None, если движок умеет всё, что плагин использует."""
    missing = sorted(set(uses) - supports.features)
    if not missing:
        return None
    return message(KERNEL, "engine.features", plugin=plugin_id, engine=engine_id, features=", ".join(missing))


def exceeded_limit(engine_id: str, instance: Instance, supports: Supports) -> Message | None:
    """Первый превышенный предел движка на этом экземпляре или None: размеры и сумма цены, затем цены пунктов."""
    limits = supports.limits
    for name, value in _sizes(instance).items():
        cap = _within_int64(limits.total) if name == "total" else getattr(limits, name)
        if cap is not None and value > cap:
            return message(KERNEL, "engine.limit", engine=engine_id, limit=name, value=value, max=cap)
    for feature, _, value, _ in _terms(instance):
        cap = _within_int64(limits.prices.get(feature, limits.price))
        if value > cap:
            return message(KERNEL, "engine.price", engine=engine_id, feature=feature, value=value, max=cap)
    return None


def cost_bound(instance: Instance, tier: str | None = None) -> int:
    """Верхняя оценка цены любого ответа в ярусе tier или во всех ярусах; по ней Б4 считает множители ярусов."""
    bounds, _ = tier_costs(instance)
    return sum(value for item_tier, value in bounds.items() if tier is None or item_tier == tier)


def tier_costs(instance: Instance) -> tuple[dict[str, int], dict[str, int]]:
    """cost_bound и единица каждого яруса за один проход; единица это самая малая штучная цена, без неё 1."""
    bounds = dict.fromkeys(instance.tiers, 0)
    units: dict[str, int] = {}
    for feature, tier, value, count in _terms(instance):
        if feature != "pair-price":
            bounds[tier] = bounds.get(tier, 0) + value * count
        if count == 1 and value:
            units[tier] = min(units.get(tier, value), value)
    for tier, amount in _pair_bounds(instance):
        bounds[tier] = bounds.get(tier, 0) + amount
    return bounds, {tier: units.get(tier, 1) for tier in bounds}


def _pair_bounds(instance: Instance) -> Iterator[tuple[str, int]]:
    prices: dict[tuple[str, str], dict[str, int]] = {}
    for pair in instance.pairs:
        for tier, amount in pair.price.items():
            routes = prices.setdefault((pair.order, tier), {})
            routes[pair.route] = routes.get(pair.route, 0) + amount
    crews = {spec.id: 1 if spec.sync_gap_min is None else 2 for spec in instance.orders}
    for (order_id, tier), routes in prices.items():
        yield tier, sum(sorted(routes.values(), reverse=True)[:crews.get(order_id, 1)])


def merge_soft_bounds(
    bounds: Iterable[SoftBound], side: Literal["lower", "upper"], tiers: Sequence[str]
) -> SoftBound | None:
    """Одна граница на сторону: выше ярус, затем дороже минута, затем теснее граница, затем раньше по порядку."""
    given = tuple(bounds)
    unknown = sorted({bound.tier for bound in given} - set(tiers))
    if unknown:
        raise ValueError(message(KERNEL, "tier.unknown", tiers=", ".join(unknown)))
    rank = {tier: -index for index, tier in enumerate(tiers)}
    tighter = -1 if side == "upper" else 1
    return max(given, key=lambda bound: (rank[bound.tier], bound.per_min, tighter * bound.at), default=None)


def solution_problem(solution: Solution, instance: Instance) -> Message | None:
    """Почему ответ движка не подходит к экземпляру, или None; проверяется ответ любого движка."""
    if solution.instance_id != instance.id:
        return message(KERNEL, "solution.instance", instance=solution.instance_id)
    routes = {spec.id for spec in instance.routes}
    orders = {spec.id: spec for spec in instance.orders}
    placed: dict[str, list[str]] = {}
    for route_id, order_ids in solution.routes.items():
        if route_id not in routes:
            return message(KERNEL, "solution.route", route=route_id)
        for order_id in order_ids:
            spec = orders.get(order_id)
            if spec is None:
                return message(KERNEL, "solution.order", order=order_id)
            if spec.allowed is not None and route_id not in spec.allowed:
                return message(KERNEL, "solution.allowed", order=order_id, route=route_id)
            placed.setdefault(order_id, []).append(route_id)
    for order_id, on in placed.items():
        visits = 1 if orders[order_id].sync_gap_min is None else 2
        if len(on) > visits or len(set(on)) < len(on):
            return message(KERNEL, "solution.duplicate", order=order_id)
        if len(on) < visits:
            return message(KERNEL, "solution.sync", order=order_id)
    return None


def write_instance(instance: Instance) -> str:
    """JSON экземпляра для внешнего движка: умолчания опущены, версия словаря есть всегда, ключи по алфавиту."""
    body = instance.model_dump(mode="json", exclude_defaults=True)
    return json.dumps({**body, "version": instance.version}, sort_keys=True, separators=(",", ":"))


def read_solution(raw: str | bytes, instance: Instance) -> Solution:
    """Ответ внешнего процесса: недоверенный JSON; ValueError с Message первым аргументом, если он не подходит."""
    data = raw.encode(errors="replace") if isinstance(raw, str) else raw
    if len(data) > MAX_SOLUTION_BYTES:
        raise ValueError(message(KERNEL, "solution.size", max_mb=MAX_SOLUTION_BYTES // (1024 * 1024)))
    try:
        solution = Solution.model_validate_json(data)
    except ValidationError as error:
        raise ValueError(message(KERNEL, "solution.schema")) from error
    if not 1 <= solution.version <= instance.version:
        raise ValueError(message(KERNEL, "solution.version", version=solution.version, kernel=instance.version))
    problem = solution_problem(solution, instance)
    if problem is not None:
        raise ValueError(problem)
    return solution


def _within_int64(cap: int | None) -> int:
    return INT64_MAX if cap is None else min(cap, INT64_MAX)


def _sizes(instance: Instance) -> dict[str, int]:
    kinds = {kind for spec in instance.orders for kind in spec.demand}
    kinds |= {kind for spec in instance.routes for kind in spec.capacity}
    matrix = next(iter(instance.travel.values()), None)
    zones = instance.zone_return.zone_of_node if instance.zone_return else ()
    return {
        "routes": len(instance.routes),
        "orders": len(instance.orders),
        "nodes": len(matrix.time_min) if matrix else 0,
        "kinds": len(kinds),
        "zones": len(set(zones)),
        "total": cost_bound(instance),
    }


def _terms(instance: Instance) -> Iterator[tuple[str, str, int, int]]:
    visits = sum(1 if spec.sync_gap_min is None else 2 for spec in instance.orders)
    longest = max((max(row, default=0) for matrix in instance.travel.values() for row in matrix.distance_m), default=0)
    for spec in instance.orders:
        crews = 1 if spec.sync_gap_min is None else 2
        yield from (("drop-price", tier, amount, 1) for tier, amount in spec.drop.items())
        for feature, bound in (("soft-start-lower", spec.soft_lower), ("soft-start-upper", spec.soft_upper)):
            if bound is not None:
                yield feature, bound.tier, bound.per_min, DAY_MIN * crews
    for spec in instance.routes:
        yield from (("fixed-price", tier, amount, 1) for tier, amount in spec.fixed.items())
        yield from (("minute-price", tier, amount, DAY_MIN) for tier, amount in spec.per_min.items())
        if spec.soft_end is not None:
            yield "soft-route-end", spec.soft_end.tier, spec.soft_end.per_min, DAY_MIN
    for pair in instance.pairs:
        yield from (("pair-price", tier, amount, 1) for tier, amount in pair.price.items())
    for leg in instance.legs:
        feature = "leg-price" if leg.mode is None else "leg-price-by-mode"
        yield feature, leg.tier, max((max(row, default=0) for row in leg.matrix), default=0), visits
    yield from (("distance-price", tier, amount, longest * visits) for tier, amount in instance.per_m.items())
    yield from (("load-spread", tier, amount, DAY_MIN) for tier, amount in instance.load_spread.items())
    if instance.zone_return is not None:
        yield from (("zone-return", tier, amount, visits) for tier, amount in instance.zone_return.price.items())
