"""Сборка (Б4): узлы и матрицы, вклады constraints, objective и initial, Instance, ярусы и порядок движков."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, fields
from types import MappingProxyType
from typing import Any, Literal

from planner.kernel import KERNEL
from planner.kernel.api import Nodes, StartPoint, View
from planner.kernel.messages import Message, message
from planner.kernel.records import Engineer, Order, Plan, Point, Vehicle
from planner.kernel.runtime import loader
from planner.kernel.runtime.loader import Registry, Scope
from planner.kernel.settings import KernelSettings, Merge
from planner.kernel.terms import (
    Allowed,
    Break,
    Capacity,
    Constraint,
    Demand,
    DistancePrice,
    DropPrice,
    ExtraService,
    FirstVisit,
    FixedPrice,
    ForbiddenPair,
    LegPrice,
    LoadSpread,
    MinutePrice,
    Objective,
    OrderWindow,
    PairPrice,
    Range,
    RouteWindow,
    SoftEnd,
    SoftStart,
    SyncVisit,
    ZoneReturn,
)
from planner.kernel.vocabulary import (
    DAY_MIN,
    INT64_MAX,
    BreakRule,
    ExtraSpec,
    Instance,
    LegSpec,
    Matrix,
    OrderSpec,
    PairSpec,
    RouteSpec,
    Search,
    SoftBound,
    Supports,
    TravelMatrix,
    Window,
    ZoneSpec,
    cost_bound,
    exceeded_limit,
    incompatibility,
    merge_soft_bounds,
    tier_costs,
    write_instance,
)

FEATURE_OF: Mapping[type, str] = MappingProxyType({
    OrderWindow: "order-window",
    RouteWindow: "route-window",
    Allowed: "allowed",
    ExtraService: "extra-service",
    ForbiddenPair: "forbidden-pairs",
    Demand: "capacity",
    Capacity: "capacity",
    Range: "range",
    SyncVisit: "sync-visit",
    Break: "break",
    FirstVisit: "first-visit",
    DropPrice: "drop-price",
    PairPrice: "pair-price",
    DistancePrice: "distance-price",
    FixedPrice: "fixed-price",
    MinutePrice: "minute-price",
    SoftEnd: "soft-route-end",
    LoadSpread: "load-spread",
    ZoneReturn: "zone-return",
})

Taken = tuple[tuple[str, Any], ...]
TIME_FIELDS = frozenset({"start", "end", "earliest", "latest", "at"})


@dataclass(frozen=True)
class Frame:
    """Основа сборки: узлы, минуты работы, транспорт, отсев, готовность, загрузка и взятый перерыв инженеров."""

    nodes: Nodes
    service_min: Mapping[str, int]
    modes: Mapping[str, str]
    notes: tuple[Message, ...] = ()
    ready_at: Mapping[str, int] = MappingProxyType({})
    load_min: Mapping[str, int] = MappingProxyType({})
    rested: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Terms:
    """Вклады одного плагина в расчёт: ограничения и слагаемые цели в порядке его ответа."""

    plugin_id: str
    constraints: tuple[Constraint, ...] = ()
    objective: tuple[Objective, ...] = ()


@dataclass(frozen=True)
class Assembled:
    """Итог сборки: экземпляр, его узлы и заметки для Plan.notes (отсев, отброшенные вклады и границы)."""

    instance: Instance
    nodes: Nodes
    notes: tuple[Message, ...] = ()


def assemble(registry: Registry, view: View, scope: Scope, engine_id: str | None = None) -> Assembled | Message:
    """Без engine_id это view.instance(); движок без обязательного пункта плагина: engine.features; fold_tiers."""
    unfit = incompatible(registry, engine_id) if engine_id else MappingProxyType({})
    if unfit:
        return next(iter(unfit.values()))
    base = frame(view)
    supports = registry.supports[engine_id] if engine_id else None
    terms = contributions(registry, scope, base.nodes)
    starting = initial(registry, scope, base.nodes, view.plan, view.kernel)
    merged = merge(base, terms, starting, view.kernel, supports, engine_id or "")
    if supports is None:
        return merged
    folded = fold_tiers(merged.instance, engine_id, supports, view.kernel.tier_merges)
    if isinstance(folded, Message):
        return folded
    single, fold_notes = folded
    return Assembled(instance=single, nodes=merged.nodes, notes=(*merged.notes, *fold_notes))


def frame(view: View) -> Frame:
    """Узлы через start_point, travel, duration вида; отсев kernel.start.missing, travel.missing, duration.missing."""
    starts, start_notes = _starts(view)
    orders, order_notes = _orders(view)
    points = (*(start.point for start in starts.values()), *(order.point for order, _ in orders))
    owners = (*(None for _ in starts), *(order.id for order, _ in orders))
    travel, travel_notes = _travel(view, starts, points, owners)
    kept = {engineer_id: start for engineer_id, start in starts.items() if start.mode in travel}
    nodes = Nodes(
        points=points,
        order_node=MappingProxyType({order.id: len(starts) + index for index, (order, _) in enumerate(orders)}),
        start_node=MappingProxyType({id: index for index, id in enumerate(starts) if id in kept}),
        travel=MappingProxyType(travel),
    )
    return Frame(
        nodes=nodes,
        service_min=MappingProxyType({order.id: minutes for order, minutes in orders}),
        modes=MappingProxyType({engineer_id: start.mode for engineer_id, start in kept.items()}),
        notes=(*start_notes, *order_notes, *travel_notes),
        ready_at=MappingProxyType({engineer_id: start.ready_at for engineer_id, start in kept.items()}),
        load_min=MappingProxyType({engineer_id: start.load_min for engineer_id, start in kept.items()}),
        rested=frozenset(id for id, state in view.day.engineers.items() if id in kept and state.break_span),
    )


def contributions(registry: Registry, scope: Scope, nodes: Nodes, excluded: Collection[str] = ()) -> tuple[Terms, ...]:
    """Ответы constraints и objective включённых плагинов, кроме excluded, по порядку конфига, каждому свой вид."""
    constraints = _answers(registry, "constraints", scope, nodes, excluded)
    objective = _answers(registry, "objective", scope, nodes, excluded)
    terms = (
        Terms(plugin_id, constraints.get(plugin_id, ()), objective.get(plugin_id, ())) for plugin_id in registry.plugins
    )
    return tuple(term for term in terms if term.constraints or term.objective)


def initial(
    registry: Registry, scope: Scope, nodes: Nodes, base: Plan | None, kernel: KernelSettings
) -> Mapping[str, tuple[str, ...]]:
    """Точка initial по правилу first; никто не ответил: маршруты base, если from_scratch выключен, иначе пусто."""
    answer = loader.first(registry, "initial", scope, lambda provider, view: provider(view, nodes))
    if answer is None:
        answer = base.routes if base is not None and not kernel.from_scratch else {}
    return MappingProxyType({route_id: tuple(order_ids) for route_id, order_ids in answer.items()})


def merge(
    frame: Frame,
    terms: Sequence[Terms],
    initial: Mapping[str, Sequence[str]],
    kernel: KernelSettings,
    supports: Supports | None = None,
    engine_id: str = "",
) -> Assembled:
    """Таблица словаря и merge_soft_bounds; tier.unknown, engine.dropped, term.range, window.*, first-visit.conflict."""
    taken, taken_notes = _taken(terms, kernel.tiers, supports, engine_id)
    orders, order_notes = _order_specs(frame, taken, kernel.tiers)
    known = {spec.id for spec in orders}
    routes, route_notes = _route_specs(frame, taken, kernel.tiers, known, supports)
    instance = Instance(
        id="",
        tiers=kernel.tiers,
        travel=dict(frame.nodes.travel),
        orders=orders,
        routes=routes,
        pairs=_pairs(taken, frame.modes, known),
        extra=_extra(taken, frame.modes, known),
        forbidden_pairs=_forbidden(taken, known),
        legs=_legs(taken),
        per_m=_totals(_group(taken, DistancePrice).get((), ()), "tier", "per_m"),
        load_spread=_totals(_group(taken, LoadSpread).get((), ()), "tier", "per_min"),
        zone_return=_zone(taken),
        initial=_known_initial(initial, frame.modes, orders) if _supported("initial-solution", supports) else {},
        search=Search(time_limit_s=kernel.time_limit_s, no_improve_s=kernel.no_improve_s, seed=kernel.seed),
    )
    instance = _with_load(instance, frame.load_min)
    digest = hashlib.sha256(write_instance(instance).encode()).hexdigest()[:16]
    instance = instance.model_copy(update={"id": digest})
    notes = (*frame.notes, *taken_notes, *order_notes, *route_notes)
    return Assembled(instance=canonical(ranked(instance)), nodes=frame.nodes, notes=notes)


def ranked(instance: Instance) -> Instance:
    """OrderSpec.rank: номер старшего яруса с ценой непостановки заявки, у заявки без цены 0."""
    orders = tuple(
        spec.model_copy(update={"rank": min(_tier_ranks(instance.tiers, spec.drop), default=0)})
        for spec in instance.orders
    )
    return instance.model_copy(update={"orders": orders})


def canonical(instance: Instance) -> Instance:
    """Канонический порядок: заявки и маршруты по id, allowed по возрастанию."""
    orders = tuple(
        spec if spec.allowed is None else spec.model_copy(update={"allowed": tuple(sorted(spec.allowed))})
        for spec in sorted(instance.orders, key=lambda spec: spec.id)
    )
    routes = tuple(sorted(instance.routes, key=lambda spec: spec.id))
    return instance.model_copy(update={"orders": orders, "routes": routes})


def fold_tiers(
    instance: Instance, engine_id: str, supports: Supports, merges: Mapping[str, Merge] = MappingProxyType({})
) -> tuple[Instance, tuple[Message, ...]] | Message:
    """Один ярус по tier_weights до предела total движка, затем exceeded_limit; больше int64: kernel.tier.overflow."""
    total = supports.limits.total
    weights, notes = tier_weights(instance, INT64_MAX if total is None else min(total, INT64_MAX), merges)
    folded = _Fold(instance.tiers[-1], weights)
    single = instance.model_copy(
        update={
            "tiers": (folded.tier,),
            "orders": tuple(folded.order(spec) for spec in instance.orders),
            "routes": tuple(folded.route(spec) for spec in instance.routes),
            "pairs": tuple(pair.model_copy(update={"price": folded.price(pair.price)}) for pair in instance.pairs),
            "legs": tuple(folded.leg(leg) for leg in instance.legs),
            "per_m": folded.price(instance.per_m),
            "load_spread": folded.price(instance.load_spread),
            "zone_return": folded.zone(instance.zone_return),
        }
    )
    if cost_bound(single) > INT64_MAX:
        return message(KERNEL, "tier.overflow", engine=engine_id)
    return exceeded_limit(engine_id, single, supports) or (single, notes)


def tier_weights(
    instance: Instance, cap: int, merges: Mapping[str, Merge]
) -> tuple[dict[str, int], tuple[Message, ...]]:
    """Строгие множители (больше cost_bound ниже); сумма больше cap: ярусы merges с ценами по одному к ярусу ниже."""
    bounds, units = tier_costs(instance)
    lower = dict(zip(instance.tiers, instance.tiers[1:], strict=False))
    steps = [tier for tier in merges if tier in lower and bounds[tier]]
    stages = [{tier: merges[tier] for tier in steps[:count]} for count in range(len(steps) + 1)]
    fits = (stage for stage in stages if _total(_stage(instance.tiers, bounds, units, stage, cap)[0], bounds) <= cap)
    active = next(fits, stages[-1])
    weights, k = _stage(instance.tiers, bounds, units, active, cap)
    return weights, tuple(_merge_note(tier, lower[tier], rule, k) for tier, rule in active.items())


def incompatible(registry: Registry, engine_id: str) -> Mapping[str, Message]:
    """Плагины, чей обязательный пункт uses движок не умеет, с причиной: такой движок в расчёт не берётся."""
    supports = registry.supports[engine_id]
    reasons = (
        (plugin_id, incompatibility(plugin_id, registry.statuses[plugin_id].manifest.uses, engine_id, supports))
        for plugin_id in registry.plugins
        if registry.statuses[plugin_id].enabled
    )
    return MappingProxyType({plugin_id: reason for plugin_id, reason in reasons if reason is not None})


def engine_order(registry: Registry, kernel: KernelSettings) -> tuple[str, ...]:
    """Правило select: KernelSettings.engine, затем движки по порядку конфига; движок с incompatible не берётся."""
    fitting = [id for id in engines(registry) if not incompatible(registry, id)]
    return (*(id for id in fitting if id == kernel.engine), *(id for id in fitting if id != kernel.engine))


def engines(registry: Registry) -> tuple[str, ...]:
    """Включённые движки по порядку конфига."""
    return tuple(dict.fromkeys(contribution.plugin_id for contribution in registry.points.get("engine", ())))


def _feature(item: Constraint | Objective) -> str:
    if isinstance(item, LegPrice):
        return "leg-price" if item.mode is None else "leg-price-by-mode"
    if isinstance(item, SoftStart):
        return f"soft-start-{item.side}"
    return FEATURE_OF[type(item)]


def _supported(feature: str, supports: Supports | None) -> bool:
    return supports is None or feature in supports.features


def _taken(
    terms: Sequence[Terms], tiers: Sequence[str], supports: Supports | None, engine_id: str
) -> tuple[Taken, tuple[Message, ...]]:
    taken: list[tuple[str, Any]] = []
    notes: list[Message] = []
    for term in terms:
        unknown = sorted({item.tier for item in term.objective} - set(tiers))
        if unknown:
            notes.append(message(KERNEL, "tier.plugin", tiers=", ".join(unknown), plugin=term.plugin_id))
        given = (*term.constraints, *(() if unknown else term.objective))
        items = tuple(item for item in given if _in_bounds(item))
        notes += (
            message(KERNEL, "term.range", plugin=term.plugin_id, feature=feature)
            for feature in dict.fromkeys(_feature(item) for item in given if not _in_bounds(item))
        )
        dropped = sorted({_feature(item) for item in items if not _supported(_feature(item), supports)})
        notes += (
            message(KERNEL, "engine.dropped", plugin=term.plugin_id, feature=feature, engine=engine_id)
            for feature in dropped
        )
        taken += ((term.plugin_id, item) for item in items if _feature(item) not in dropped)
    return tuple(taken), tuple(notes)


def _in_bounds(item: Constraint | Objective) -> bool:
    values = {field.name: getattr(item, field.name) for field in fields(item)}
    numbers = [value for value in values.values() if type(value) is int]
    cells = [cell for row in values.get("matrix", ()) for cell in row]
    times = [values[name] for name in TIME_FIELDS if name in values]
    rest = not isinstance(item, Break) or item.minutes > 0
    return rest and all(value >= 0 for value in (*numbers, *cells)) and all(value <= DAY_MIN for value in times)


def _group(taken: Taken, kind: type, *fields: str) -> dict[Any, list[tuple[str, Any]]]:
    grouped: dict[Any, list[tuple[str, Any]]] = {}
    for plugin_id, item in taken:
        if isinstance(item, kind):
            key = tuple(getattr(item, name) for name in fields)
            grouped.setdefault(key[0] if len(key) == 1 else key, []).append((plugin_id, item))
    return grouped


def _totals(group: Sequence[tuple[str, Any]], key: str, value: str) -> dict[str, int]:
    totals: dict[str, int] = {}
    for _, item in group:
        name, amount = getattr(item, key), getattr(item, value)
        totals[name] = totals.get(name, 0) + amount
    return totals


def _least(group: Sequence[tuple[str, Any]], key: str, value: str) -> dict[str, int]:
    least: dict[str, int] = {}
    for _, item in group:
        name, amount = getattr(item, key), getattr(item, value)
        least[name] = min(least.get(name, amount), amount)
    return least


def _tier_ranks(tiers: Sequence[str], price: Mapping[str, int]) -> Iterator[int]:
    return (tiers.index(tier) for tier, amount in price.items() if amount)


def _bounds(group: Sequence[tuple[str, Any]], floor: int = 0) -> tuple[int, int] | None:
    if not group and not floor:
        return None
    start = max((item.start for _, item in group), default=0)
    return max(start, floor), min((item.end for _, item in group), default=DAY_MIN)


def _window(bounds: tuple[int, int] | None) -> Window | None:
    return None if bounds is None else Window(start=bounds[0], end=bounds[1])


def _soft(
    group: Sequence[tuple[str, Any]], side: Literal["lower", "upper"], tiers: Sequence[str], target: str
) -> tuple[SoftBound | None, tuple[Message, ...]]:
    bounds = [(plugin_id, SoftBound(at=item.at, tier=item.tier, per_min=item.per_min)) for plugin_id, item in group]
    winner = merge_soft_bounds((bound for _, bound in bounds), side, tiers)
    losers = (plugin_id for plugin_id, bound in bounds if bound is not winner)
    return winner, tuple(message(KERNEL, "soft.dropped", plugin=plugin_id, id=target) for plugin_id in losers)


def _order_specs(
    frame: Frame, taken: Taken, tiers: Sequence[str]
) -> tuple[tuple[OrderSpec, ...], tuple[Message, ...]]:
    windows = _group(taken, OrderWindow, "order_id")
    allowed = _group(taken, Allowed, "order_id")
    demand = _group(taken, Demand, "order_id")
    drops = _group(taken, DropPrice, "order_id")
    syncs = _group(taken, SyncVisit, "order_id")
    soft = _group(taken, SoftStart, "order_id", "side")
    specs: list[OrderSpec] = []
    notes: list[Message] = []
    for order_id, minutes in frame.service_min.items():
        bounds = _bounds(windows.get(order_id, ()))
        if bounds is not None and bounds[0] > bounds[1]:
            notes.append(message(KERNEL, "window.empty", order=order_id))
            continue
        soft_lower, lower_notes = _soft(soft.get((order_id, "lower"), ()), "lower", tiers, order_id)
        soft_upper, upper_notes = _soft(soft.get((order_id, "upper"), ()), "upper", tiers, order_id)
        notes += (*lower_notes, *upper_notes)
        given = [item.engineer_ids for _, item in allowed.get(order_id, ())]
        specs.append(
            OrderSpec(
                id=order_id,
                node=frame.nodes.order_node[order_id],
                service_min=minutes,
                window=_window(bounds),
                allowed=tuple(sorted(set(frame.modes).intersection(*given))) if given else None,
                demand=_totals(demand.get(order_id, ()), "kind", "amount"),
                drop=_totals(drops.get(order_id, ()), "tier", "amount"),
                soft_lower=soft_lower,
                soft_upper=soft_upper,
                sync_gap_min=min((item.max_gap_min for _, item in syncs.get(order_id, ())), default=None),
            )
        )
    return tuple(specs), tuple(notes)


def _route_specs(
    frame: Frame, taken: Taken, tiers: Sequence[str], known: Collection[str], supports: Supports | None
) -> tuple[tuple[RouteSpec, ...], tuple[Message, ...]]:
    windows = _group(taken, RouteWindow, "engineer_id")
    capacity = _group(taken, Capacity, "engineer_id")
    ranges = _group(taken, Range, "engineer_id")
    breaks = _group(taken, Break, "engineer_id")
    fixed = _group(taken, FixedPrice, "engineer_id")
    per_min = _group(taken, MinutePrice, "engineer_id")
    ends = _group(taken, SoftEnd, "engineer_id")
    firsts = _group(taken, FirstVisit, "engineer_id")
    timed = _supported("route-window", supports)
    specs: list[RouteSpec] = []
    notes: list[Message] = []
    for engineer_id, mode in frame.modes.items():
        bounds = _bounds(windows.get(engineer_id, ()), frame.ready_at.get(engineer_id, 0)) if timed else None
        if bounds is not None and bounds[0] > bounds[1]:
            notes.append(message(KERNEL, "window.closed", engineer=engineer_id))
            continue
        rest = None if engineer_id in frame.rested else _break(breaks.get(engineer_id, ()))
        if rest is not None and rest.earliest > rest.latest:
            notes.append(message(KERNEL, "break.empty", engineer=engineer_id))
            rest = None
        soft_end, end_notes = _soft(ends.get(engineer_id, ()), "upper", tiers, engineer_id)
        first = sorted({item.order_id for _, item in firsts.get(engineer_id, ())})
        if len(first) > 1:
            notes.append(message(KERNEL, "first-visit.conflict", engineer=engineer_id, orders=tuple(first)))
        notes += end_notes
        specs.append(
            RouteSpec(
                id=engineer_id,
                mode=mode,
                start_node=frame.nodes.start_node[engineer_id],
                window=_window(bounds),
                capacity=_least(capacity.get(engineer_id, ()), "kind", "amount"),
                max_distance_m=min((item.max_m for _, item in ranges.get(engineer_id, ())), default=None),
                break_rule=rest,
                fixed=_totals(fixed.get(engineer_id, ()), "tier", "amount"),
                per_min=_totals(per_min.get(engineer_id, ()), "tier", "amount"),
                soft_end=soft_end,
                first_visit=first[0] if len(first) == 1 and first[0] in known else None,
            )
        )
    return tuple(specs), tuple(notes)


def _break(group: Sequence[tuple[str, Any]]) -> BreakRule | None:
    if not group:
        return None
    return BreakRule(
        earliest=max(item.earliest for _, item in group),
        latest=min(item.latest for _, item in group),
        minutes=max(item.minutes for _, item in group),
    )


def _pairs(taken: Taken, routes: Collection[str], known: Collection[str]) -> tuple[PairSpec, ...]:
    return tuple(
        PairSpec(route=route_id, order=order_id, price=_totals(group, "tier", "amount"))
        for (route_id, order_id), group in _group(taken, PairPrice, "engineer_id", "order_id").items()
        if route_id in routes and order_id in known
    )


def _extra(taken: Taken, routes: Collection[str], known: Collection[str]) -> tuple[ExtraSpec, ...]:
    return tuple(
        ExtraSpec(route=route_id, order=order_id, minutes=sum(item.minutes for _, item in group))
        for (route_id, order_id), group in _group(taken, ExtraService, "engineer_id", "order_id").items()
        if route_id in routes and order_id in known
    )


def _forbidden(taken: Taken, known: Collection[str]) -> tuple[tuple[str, str], ...]:
    pairs = {
        (min(item.first, item.second), max(item.first, item.second))
        for _, item in taken
        if isinstance(item, ForbiddenPair) and item.first in known and item.second in known
    }
    return tuple(sorted(pairs))


def _legs(taken: Taken) -> tuple[LegSpec, ...]:
    return tuple(
        LegSpec(tier=tier, matrix=_matrix_sum(item.matrix for _, item in group), mode=mode)
        for (tier, mode), group in _group(taken, LegPrice, "tier", "mode").items()
    )


def _zone(taken: Taken) -> ZoneSpec | None:
    first = next((item for _, item in taken if isinstance(item, ZoneReturn)), None)
    if first is None:
        return None
    return ZoneSpec(zone_of_node=first.zone_of_node, price={first.tier: first.amount})


def _matrix_sum(matrices: Iterable[Matrix]) -> Matrix:
    return tuple(tuple(map(sum, zip(*rows, strict=True))) for rows in zip(*matrices, strict=True))


def _known_initial(
    initial: Mapping[str, Sequence[str]], routes: Collection[str], orders: Sequence[OrderSpec]
) -> dict[str, tuple[str, ...]]:
    """Стартовые маршруты известных инженеров без чужих и запрещённых allowed визитов; пустой маршрут убирается."""
    allowed = {spec.id: spec.allowed for spec in orders}
    kept = {
        route_id: tuple(order_id for order_id in order_ids if _may(allowed, order_id, route_id))
        for route_id, order_ids in initial.items()
        if route_id in routes
    }
    return {route_id: order_ids for route_id, order_ids in kept.items() if order_ids}


def _may(allowed: Mapping[str, Collection[str] | None], order_id: str, route_id: str) -> bool:
    return order_id in allowed and (allowed[order_id] is None or route_id in allowed[order_id])


def _with_load(instance: Instance, load_min: Mapping[str, int]) -> Instance:
    if not instance.load_spread:
        return instance
    routes = tuple(spec.model_copy(update={"initial_load_min": load_min.get(spec.id, 0)}) for spec in instance.routes)
    return instance.model_copy(update={"routes": routes})


def _answers(
    registry: Registry, point: str, scope: Scope, nodes: Nodes, excluded: Collection[str]
) -> dict[str, tuple[Any, ...]]:
    answers: dict[str, tuple[Any, ...]] = {}
    for plugin_id, given in loader.collect(
        registry, point, scope, lambda source, view: tuple(source(view, nodes)), excluded=excluded
    ):
        answers[plugin_id] = (*answers.get(plugin_id, ()), *given)
    return answers


@dataclass(frozen=True)
class _Start:
    """Старт инженера в сборке: точка, вид транспорта, минута готовности и начальная загрузка."""

    point: Point
    mode: str
    ready_at: int
    load_min: int


def _starts(view: View) -> tuple[dict[str, _Start], tuple[Message, ...]]:
    starts: dict[str, _Start] = {}
    notes: list[Message] = []
    for engineer in sorted(view.all(Engineer), key=lambda record: record.id):
        state = view.day.engineers.get(engineer.id)
        if state is not None and state.closed:
            continue
        started = state is not None and state.position is not None
        start = StartPoint(state.position) if started else view.start_point(engineer)
        if start is None:
            notes.append(message(KERNEL, "start.missing", engineer=engineer.id))
            continue
        ready_at = max(state.free_at if state else view.day.at, start.ready_at or 0)
        starts[engineer.id] = _Start(start.point, _mode(view, engineer), ready_at, state.load_min if state else 0)
    return starts, tuple(notes)


def _mode(view: View, engineer: Engineer) -> str:
    vehicle = view.get(Vehicle, engineer.vehicle_id) if engineer.vehicle_id else None
    return vehicle.mode if vehicle else engineer.mode


def _orders(view: View) -> tuple[tuple[tuple[Order, int], ...], tuple[Message, ...]]:
    orders: list[tuple[Order, int]] = []
    notes: list[Message] = []
    for order in sorted(filter(None, (view.get(Order, id) for id in view.day.pool)), key=lambda record: record.id):
        minutes = None if order.point is None else view.duration(order)
        if order.point is None:
            notes.append(message(KERNEL, "point.missing", order=order.id))
        elif minutes is None:
            notes.append(message(KERNEL, "duration.missing", order=order.id))
        else:
            orders.append((order, minutes))
    return tuple(orders), tuple(notes)


def _travel(
    view: View, starts: Mapping[str, _Start], points: Sequence[Point], owners: Sequence[str | None]
) -> tuple[dict[str, TravelMatrix], tuple[Message, ...]]:
    travel: dict[str, TravelMatrix] = {}
    notes: list[Message] = []
    for mode in sorted({start.mode for start in starts.values()}):
        matrix = view.travel(mode, points, owners)
        if matrix is None:
            riders = (id for id, start in starts.items() if start.mode == mode)
            notes += (message(KERNEL, "travel.missing", engineer=id, mode=mode) for id in riders)
        else:
            travel[mode] = matrix
    return travel, tuple(notes)


def _stage(
    tiers: Sequence[str], bounds: Mapping[str, int], units: Mapping[str, int], active: Mapping[str, Merge], cap: int
) -> tuple[dict[str, int], int]:
    """Множители при слияниях active и самое большое k от 2, при котором сумма не больше cap."""
    if "weighted" not in active.values():
        return _weights(tiers, bounds, units, active, 1), 1
    k = _largest(lambda k: _total(_weights(tiers, bounds, units, active, k), bounds) <= cap, cap)
    return _weights(tiers, bounds, units, active, k), k


def _weights(
    tiers: Sequence[str], bounds: Mapping[str, int], units: Mapping[str, int], active: Mapping[str, Merge], k: int
) -> dict[str, int]:
    """Снизу вверх от _needs: строгий больше всего ниже; bounded весь в единице ниже; weighted как k единиц ниже."""
    needs = _needs(tiers, bounds, units, active, k)
    weights: dict[str, int] = {}
    below = 0
    for tier, lower in reversed(tuple(zip(tiers, (*tiers[1:], None), strict=True))):
        rule = active.get(tier)
        if rule == "bounded":
            weights[tier] = weights[lower] * units[lower] // bounds[tier]
        elif rule == "weighted":
            weights[tier] = -(-k * weights[lower] * units[lower] // units[tier])
        else:
            weights[tier] = max(below + 1, needs[tier])
        below += weights[tier] * bounds[tier]
    return weights


def _needs(
    tiers: Sequence[str], bounds: Mapping[str, int], units: Mapping[str, int], active: Mapping[str, Merge], k: int
) -> dict[str, int]:
    """Сверху вниз наименьший множитель яруса, при котором слитые над ним ярусы держат правило и весят не меньше 1."""
    needs: dict[str, int] = {}
    for upper, tier in zip((None, *tiers[:-1]), tiers, strict=True):
        rule = active.get(upper)
        if rule == "bounded":
            needs[tier] = -(-needs[upper] * bounds[upper] // units[tier])
        elif rule == "weighted":
            needs[tier] = (needs[upper] - 1) * units[upper] // (k * units[tier]) + 1
        else:
            needs[tier] = 1
    return needs


def _total(weights: Mapping[str, int], bounds: Mapping[str, int]) -> int:
    return sum(weight * bounds[tier] for tier, weight in weights.items())


def _largest(fits: Callable[[int], bool], cap: int) -> int:
    """Самое большое k от 2 до cap, при котором fits; не подходит и 2: 2."""
    low, high = 2, max(cap, 2)
    if not fits(low):
        return low
    while low < high:
        middle = (low + high + 1) // 2
        low, high = (middle, high) if fits(middle) else (low, middle - 1)
    return low


def _merge_note(tier: str, into: str, rule: Merge, k: int) -> Message:
    if rule == "bounded":
        return message(KERNEL, "tier.bounded", tier=tier, into=into)
    return message(KERNEL, "tier.weighted", tier=tier, into=into, k=k)


@dataclass(frozen=True)
class _Fold:
    """Перевод цен ярусов в один ярус tier по множителям weights."""

    tier: str
    weights: Mapping[str, int]

    def price(self, price: Mapping[str, int]) -> dict[str, int]:
        """Цена по ярусам в цену одного яруса; пустая остаётся пустой."""
        if not price:
            return {}
        return {self.tier: sum(self.weights[tier] * amount for tier, amount in price.items())}

    def bound(self, bound: SoftBound | None) -> SoftBound | None:
        """Мягкая граница с ценой минуты в одном ярусе."""
        if bound is None:
            return None
        return bound.model_copy(update={"tier": self.tier, "per_min": self.weights[bound.tier] * bound.per_min})

    def order(self, spec: OrderSpec) -> OrderSpec:
        """Заявка с ценой непостановки и мягкими границами в одном ярусе."""
        return spec.model_copy(
            update={
                "drop": self.price(spec.drop),
                "soft_lower": self.bound(spec.soft_lower),
                "soft_upper": self.bound(spec.soft_upper),
            }
        )

    def route(self, spec: RouteSpec) -> RouteSpec:
        """Маршрут с ценой инженера, минуты и мягким концом в одном ярусе."""
        return spec.model_copy(
            update={
                "fixed": self.price(spec.fixed),
                "per_min": self.price(spec.per_min),
                "soft_end": self.bound(spec.soft_end),
            }
        )

    def zone(self, zone: ZoneSpec | None) -> ZoneSpec | None:
        """Цена возврата в зону в одном ярусе."""
        return None if zone is None else zone.model_copy(update={"price": self.price(zone.price)})

    def leg(self, leg: LegSpec) -> LegSpec:
        """Матрица цены отрезка в одном ярусе."""
        weight = self.weights[leg.tier]
        matrix = tuple(tuple(weight * amount for amount in row) for row in leg.matrix)
        return leg.model_copy(update={"tier": self.tier, "matrix": matrix})
