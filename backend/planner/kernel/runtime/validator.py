"""Валидатор базы (Б6): плановое расписание, нарушения и цена по ярусам из сведённого словаря, без core/validate."""

from __future__ import annotations

import itertools
from collections import Counter
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Any

from planner.kernel import KERNEL
from planner.kernel.api import Nodes
from planner.kernel.evaluation import Evaluation, Metric, Violation
from planner.kernel.messages import Message, message
from planner.kernel.records import DayState, Route, Visit
from planner.kernel.runtime import loader
from planner.kernel.runtime.loader import Registry, Scope
from planner.kernel.vocabulary import (
    BreakRule,
    Instance,
    OrderSpec,
    RouteSpec,
    Solution,
    TravelMatrix,
    solution_problem,
)


def evaluate(
    routes: Mapping[str, Sequence[str]],
    instance: Instance,
    nodes: Nodes,
    state: DayState,
    only: Collection[str] | None = None,
    previous: Evaluation | None = None,
) -> Evaluation:
    """Времена, unassigned, cost, base_metrics, kernel.violation.<feature> и .past; маршруты вне only из previous."""
    given = _Inputs.of(instance, nodes, state)
    started = (engineer_id for engineer_id, engineer in state.engineers.items() if engineer.done)
    engineers = tuple(dict.fromkeys([*routes, *started]))
    kept = _kept(engineers, only, previous, given.orders)
    planned = {
        engineer_id: given.route(engineer_id, routes.get(engineer_id, ()))
        for engineer_id in engineers
        if engineer_id not in kept
    }
    merged = {engineer_id: kept.get(engineer_id) or planned[engineer_id][0] for engineer_id in engineers}
    carried = tuple(
        violation
        for violation in (previous.violations if previous else ())
        if violation.engineer_id in kept and violation.message.key.startswith(f"{KERNEL}.violation.")
    )
    found = (violation for _, violations in planned.values() for violation in violations)
    placed = {visit.order_id for route in merged.values() for visit in route.visits}
    waiting = dict.fromkeys([*(spec.id for spec in instance.orders), *state.pool])
    return Evaluation(
        routes=MappingProxyType(merged),
        violations=(*carried, *found, *_sync(merged, instance), *_duplicates(merged, instance)),
        unassigned=tuple(order_id for order_id in waiting if order_id not in placed),
        metrics=base_metrics(merged, instance, state),
        cost=MappingProxyType(cost(merged, instance, nodes)),
    )


def route_evaluator(instance: Instance, nodes: Nodes, state: DayState):
    """Проверка вставок в один маршрут с переиспользованием индексов дня."""
    return _Inputs.of(instance, nodes, state).route


def cost(routes: Mapping[str, Route], instance: Instance, nodes: Nodes) -> dict[str, int]:
    """Цена по ярусам instance.tiers из времён валидатора, по образцу validator_cost в rust_solver.py."""
    total = dict.fromkeys(instance.tiers, 0)
    for price, times in _priced(routes, instance):
        for tier, amount in price.items():
            total[tier] = total.get(tier, 0) + amount * times
    return total


def base_metrics(routes: Mapping[str, Route], instance: Instance, state: DayState) -> tuple[Metric, ...]:
    """Показатели без правил ТЗ: заявки, инженеры, пробег и время в пути с прерванной дорогой, пройденное и остаток."""
    used = [route for route in routes.values() if route.visits]
    placed = len({visit.order_id for route in used for visit in route.visits})
    engineers = state.engineers.values()
    done = [visit for engineer in engineers for visit in engineer.done]
    cut_m = sum(engineer.distance_m for engineer in engineers) - sum(visit.travel_m for visit in done)
    cut_min = sum(engineer.load_min for engineer in engineers) - sum(visit.travel_min + _work(visit) for visit in done)
    behind = [_behind(visit, state.at, engineer.break_span) for engineer in engineers for visit in engineer.done]
    distance = sum(route.distance_m for route in used) + cut_m
    travel = sum(route.travel_min for route in used) + cut_min
    spent_m = cut_m + sum(metres for _, metres in behind)
    spent_min = cut_min + sum(minutes for minutes, _ in behind)
    left_m, left_min = distance - spent_m, travel - spent_min
    return (
        Metric("kernel.placed", placed, message(KERNEL, "metric.placed"), "higher", "count"),
        Metric("kernel.engineers", len(used), message(KERNEL, "metric.engineers"), "lower", "count"),
        Metric("kernel.distance", distance, message(KERNEL, "metric.distance"), "lower", "m"),
        Metric("kernel.distance.spent", spent_m, message(KERNEL, "metric.distance-spent"), None, "m"),
        Metric("kernel.distance.left", left_m, message(KERNEL, "metric.distance-remaining"), "lower", "m"),
        Metric("kernel.time", travel, message(KERNEL, "metric.time"), "lower", "min"),
        Metric("kernel.time.spent", spent_min, message(KERNEL, "metric.time-spent"), None, "min"),
        Metric("kernel.time.left", left_min, message(KERNEL, "metric.time-remaining"), "lower", "min"),
    )


def _work(visit: Visit) -> int:
    return visit.finish - visit.start


def _overlap(start: int, end: int, span: tuple[int, int] | None) -> int:
    if span is None:
        return 0
    return max(0, min(end, span[1]) - max(start, span[0]))


def _behind(visit: Visit, at: int, span: tuple[int, int] | None) -> tuple[int, int]:
    """Минуты и метры дороги к визиту, пройденные к минуте at; у дороги в пути метры по доле минут."""
    elapsed = at - visit.depart - _overlap(visit.depart, min(at, visit.arrive), span)
    minutes = min(max(elapsed, 0), visit.travel_min)
    return minutes, round(visit.travel_m * minutes / visit.travel_min) if visit.travel_min else visit.travel_m


def admit(solution: Solution, instance: Instance) -> Mapping[str, tuple[str, ...]] | Message:
    """Маршруты ответа любого движка после solution_problem или его причина kernel.solution.*."""
    problem = solution_problem(solution, instance)
    return problem if problem is not None else MappingProxyType(dict(solution.routes))


def with_plugins(evaluation: Evaluation, registry: Registry, scope: Scope) -> Evaluation:
    """Оценка с нарушениями checks и показателями metrics всех включённых плагинов по порядку конфига."""
    checks = _read(registry, "checks", scope, evaluation)
    metrics = _read(registry, "metrics", scope, evaluation)
    return replace(evaluation, violations=(*evaluation.violations, *checks), metrics=(*evaluation.metrics, *metrics))


def _read(registry: Registry, point: str, scope: Scope, evaluation: Evaluation) -> tuple[Any, ...]:
    answers = loader.collect(registry, point, scope, lambda reader, view: tuple(reader(evaluation, view)))
    return tuple(item for _, items in answers for item in items)


def _kept(
    engineers: Sequence[str], only: Collection[str] | None, previous: Evaluation | None, orders: Collection[str]
) -> Mapping[str, Route]:
    if only is None or previous is None:
        return {}
    outside = (engineer_id for engineer_id in engineers if engineer_id not in only)
    routes = {engineer_id: previous.routes[engineer_id] for engineer_id in outside if engineer_id in previous.routes}
    return {
        engineer_id: route
        for engineer_id, route in routes.items()
        if all(visit.frozen or visit.order_id in orders for visit in route.visits)
    }


@dataclass(frozen=True)
class _Inputs:
    """Входы одной оценки, разложенные по id для расчёта маршрутов."""

    instance: Instance
    nodes: Nodes
    state: DayState
    orders: Mapping[str, OrderSpec]
    specs: Mapping[str, RouteSpec]
    extra: Mapping[tuple[str, str], int]
    frozen: Mapping[str, str]

    @classmethod
    def of(cls, instance: Instance, nodes: Nodes, state: DayState) -> _Inputs:
        """Входы с заявками, маршрутами и добавочными минутами по id."""
        return cls(
            instance=instance,
            nodes=nodes,
            state=state,
            orders={spec.id: spec for spec in instance.orders},
            specs={spec.id: spec for spec in instance.routes},
            extra={(item.route, item.order): item.minutes for item in instance.extra},
            frozen={
                visit.order_id: engineer.engineer_id for engineer in state.engineers.values() for visit in engineer.done
            },
        )

    def route(self, engineer_id: str, order_ids: Sequence[str]) -> tuple[Route, tuple[Violation, ...]]:
        """Маршрут инженера: замороженные визиты как есть, остальные по порядку; изменённое прошлое это past."""
        engineer = self.state.engineers.get(engineer_id)
        done = engineer.done if engineer else ()
        past = tuple(_past(engineer_id, order_ids, done, self.frozen))
        ahead = tuple(order_id for order_id in order_ids if order_id not in self.frozen)
        timeline, found = self.upcoming(engineer_id, ahead)
        return _joined(done, timeline, self.taken(engineer_id)), (*past, *found)

    def upcoming(self, engineer_id: str, order_ids: Sequence[str]) -> tuple[Route, tuple[Violation, ...]]:
        """Незамороженная часть маршрута и её нарушения."""
        spec = self.specs.get(engineer_id)
        if spec is None:
            return Route(engineer_id=engineer_id), tuple(_refused(order_id, engineer_id) for order_id in order_ids)
        unknown = tuple(_unknown(order_id, engineer_id) for order_id in order_ids if order_id not in self.orders)
        orders = tuple(self.orders[order_id] for order_id in order_ids if order_id in self.orders)
        refused = (order.id for order in orders if order.allowed is not None and engineer_id not in order.allowed)
        timeline, missed = self.schedule(orders, spec)
        return timeline, (
            *unknown,
            *(_refused(order_id, engineer_id) for order_id in refused),
            *_timing(timeline, orders, spec),
            *missed,
            *_capacity(orders, spec),
            *_route_rules(timeline, spec, self.instance),
        )

    def schedule(self, orders: Sequence[OrderSpec], spec: RouteSpec) -> tuple[Route, tuple[Violation, ...]]:
        """Времена с перерывом без нарушений времени: раньше конец, затем перерыв; иначе без перерыва и нарушение."""
        clock = self.ready(spec)
        timeline = self.timeline(orders, spec, clock)
        if not self.needs_break(spec, orders, clock):
            return replace(timeline, break_span=self.taken(spec.id)), ()
        slots = range(len(orders) + 1)
        options = [option for slot in slots if (option := self.timeline(orders, spec, clock, slot)) is not None]
        best = min(options, key=lambda option: (_misses(option, orders, spec), option.end, option.break_span))
        if _misses(best, orders, spec) == 0:
            return best, ()
        rule = spec.break_rule
        missed = message(KERNEL, "violation.break", engineer_id=spec.id, earliest=rule.earliest, latest=rule.latest)
        return timeline, (Violation(missed, engineer_id=spec.id),)

    def needs_break(self, spec: RouteSpec, orders: Sequence[OrderSpec], clock: int) -> bool:
        """Перерыв нужен непустому маршруту, если его ещё не было и окно его начала не прошло к выезду."""
        rule = spec.break_rule
        return bool(orders) and self.taken(spec.id) is None and rule is not None and _pause(clock, rule) is not None

    def taken(self, engineer_id: str) -> tuple[int, int] | None:
        """Перерыв, который инженер уже взял по состоянию дня."""
        engineer = self.state.engineers.get(engineer_id)
        return engineer.break_span if engineer else None

    def ready(self, spec: RouteSpec) -> int:
        """Минута выезда: не раньше окна маршрута, free_at, а у инженера без состояния не раньше минуты дня."""
        engineer = self.state.engineers.get(spec.id)
        return max(spec.window.start if spec.window else 0, engineer.free_at if engineer else self.state.at)

    def timeline(
        self, orders: Sequence[OrderSpec], spec: RouteSpec, clock: int, slot: int | None = None
    ) -> Route | None:
        """Времена визитов с перерывом на отрезке к визиту slot или после последнего; None вне окна перерыва."""
        matrix: TravelMatrix = self.nodes.travel[spec.mode]
        node, visits, wait, span = spec.start_node, [], 0, None
        for index, order in enumerate(orders):
            leg = matrix.time_min[node][order.node]
            depart, arrive, rest, resume = clock, clock + leg, 0, 0
            if index == slot:
                span = _pause(clock, spec.break_rule)
                if span is None:
                    return None
                depart, arrive, rest = _paused(span, clock, arrive)
                resume = span[1]
            start = max(arrive, resume, order.window.start if order.window else 0)
            finish = start + order.service_min + self.extra.get((spec.id, order.id), 0)
            visits.append(Visit(order.id, depart, arrive, start, finish, leg, matrix.distance_m[node][order.node]))
            wait += start - arrive - rest
            node, clock = order.node, finish
        if slot == len(orders):
            span = _pause(clock, spec.break_rule)
            if span is None:
                return None
            clock = span[1]
        return Route(
            engineer_id=spec.id,
            visits=tuple(visits),
            end=clock,
            break_span=span,
            distance_m=sum(visit.travel_m for visit in visits),
            travel_min=sum(visit.travel_min for visit in visits),
            work_min=sum(visit.finish - visit.start for visit in visits),
            wait_min=wait,
        )


def _priced(routes: Mapping[str, Route], instance: Instance) -> Iterator[tuple[Mapping[str, int], int]]:
    specs = {spec.id: spec for spec in instance.routes}
    orders = {spec.id: spec for spec in instance.orders}
    planned = {
        engineer_id: tuple(visit for visit in route.visits if not visit.frozen) for engineer_id, route in routes.items()
    }
    placed = {(engineer_id, visit.order_id) for engineer_id, visits in planned.items() for visit in visits}
    served = {order_id for _, order_id in placed}
    yield from ((spec.drop, 1) for spec in instance.orders if spec.id not in served and spec.allowed != ())
    yield from ((pair.price, 1) for pair in instance.pairs if (pair.route, pair.order) in placed)
    loads = []
    for engineer_id, visits in planned.items():
        spec = specs.get(engineer_id)
        if spec is None or not visits:
            continue
        load = sum(visit.travel_min + visit.finish - visit.start for visit in visits)
        loads.append((spec.initial_load_min, spec.initial_load_min + load))
        yield from _route_prices(visits, orders, spec, instance)
    if loads:
        yield instance.load_spread, max(final for _, final in loads) - min(initial for initial, _ in loads)


def _route_prices(
    visits: Sequence[Visit], orders: Mapping[str, OrderSpec], spec: RouteSpec, instance: Instance
) -> Iterator[tuple[Mapping[str, int], int]]:
    yield spec.fixed, 1
    yield instance.per_m, sum(visit.travel_m for visit in visits)
    yield spec.per_min, visits[-1].finish - visits[0].depart
    yield from _late_prices(visits, orders, spec)
    path = (spec.start_node, *(orders[visit.order_id].node for visit in visits))
    for leg in instance.legs:
        if leg.mode in (None, spec.mode):
            yield {leg.tier: sum(leg.matrix[here][there] for here, there in itertools.pairwise(path))}, 1
    if instance.zone_return is not None:
        yield instance.zone_return.price, _returns([instance.zone_return.zone_of_node[node] for node in path])


def _late_prices(
    visits: Sequence[Visit], orders: Mapping[str, OrderSpec], spec: RouteSpec
) -> Iterator[tuple[Mapping[str, int], int]]:
    for visit in visits:
        lower, upper = orders[visit.order_id].soft_lower, orders[visit.order_id].soft_upper
        if lower is not None:
            yield {lower.tier: lower.per_min}, max(0, lower.at - visit.start)
        if upper is not None:
            yield {upper.tier: upper.per_min}, max(0, visit.start - upper.at)
    if spec.soft_end is not None:
        yield {spec.soft_end.tier: spec.soft_end.per_min}, max(0, visits[-1].finish - spec.soft_end.at)


def _returns(zones: Sequence[int]) -> int:
    runs = [zone for index, zone in enumerate(zones) if index == 0 or zones[index - 1] != zone]
    return len(runs) - len(set(runs))


def _sync(routes: Mapping[str, Route], instance: Instance) -> Iterator[Violation]:
    for order in instance.orders:
        if order.sync_gap_min is None:
            continue
        crews = [
            (engineer_id, visit.start)
            for engineer_id, route in routes.items()
            for visit in route.visits
            if visit.order_id == order.id
        ]
        starts = [start for _, start in crews]
        one_crew = len({engineer_id for engineer_id, _ in crews}) < len(crews)
        if len(starts) not in (0, 2) or one_crew or (starts and max(starts) - min(starts) > order.sync_gap_min):
            found = message(KERNEL, "violation.sync-visit", order_id=order.id, gap_min=order.sync_gap_min)
            yield Violation(found, order_id=order.id)


def _duplicates(routes: Mapping[str, Route], instance: Instance) -> Iterator[Violation]:
    synced = {order.id for order in instance.orders if order.sync_gap_min is not None}
    placed = Counter(visit.order_id for route in routes.values() for visit in route.visits)
    for order_id, times in placed.items():
        if times > 1 and order_id not in synced:
            yield Violation(message(KERNEL, "violation.duplicate", order_id=order_id), order_id=order_id)


def _past(
    engineer_id: str, order_ids: Sequence[str], done: Sequence[Visit], frozen: Mapping[str, str]
) -> Iterator[Violation]:
    prefix = tuple(order_ids[: len(done)])
    moved = [visit.order_id for index, visit in enumerate(done) if prefix[index : index + 1] != (visit.order_id,)]
    taken = [order_id for order_id in order_ids if frozen.get(order_id, engineer_id) != engineer_id]
    for order_id in (*moved, *taken):
        found = message(KERNEL, "violation.past", engineer_id=engineer_id, order_id=order_id)
        yield Violation(found, order_id=order_id, engineer_id=engineer_id)


def _joined(done: Sequence[Visit], route: Route, taken: tuple[int, int] | None) -> Route:
    span = route.break_span or taken
    return replace(
        route,
        visits=(*done, *route.visits),
        end=max(route.end, max((visit.finish for visit in done), default=0)),
        break_span=span,
        distance_m=route.distance_m + sum(visit.travel_m for visit in done),
        travel_min=route.travel_min + sum(visit.travel_min for visit in done),
        work_min=route.work_min + sum(visit.finish - visit.start for visit in done),
        wait_min=route.wait_min + sum(
            max(0, visit.start - visit.arrive - _overlap(visit.arrive, visit.start, span))
            for visit in done
        ),
    )


def _pause(clock: int, rule: BreakRule) -> tuple[int, int] | None:
    start = max(clock, rule.earliest)
    return (start, start + rule.minutes) if start <= rule.latest else None


def _paused(span: tuple[int, int], clock: int, arrive: int) -> tuple[int, int, int]:
    pause, resume = span
    if pause >= arrive:
        return clock, arrive, resume - pause
    return (resume if pause == clock else clock), arrive + resume - pause, 0


def _misses(route: Route, orders: Sequence[OrderSpec], spec: RouteSpec) -> int:
    late = spec.window is not None and route.end > spec.window.end
    return len(tuple(_timing(route, orders, spec))) + late


def _unknown(order_id: str, engineer_id: str) -> Violation:
    return Violation(
        message(KERNEL, "violation.unknown", order_id=order_id), order_id=order_id, engineer_id=engineer_id
    )


def _refused(order_id: str, engineer_id: str) -> Violation:
    found = message(KERNEL, "violation.allowed", order_id=order_id, engineer_id=engineer_id)
    return Violation(found, order_id=order_id, engineer_id=engineer_id)


def _route_rules(route: Route, spec: RouteSpec, instance: Instance) -> Iterator[Violation]:
    served = {visit.order_id for visit in route.visits}
    for first, second in instance.forbidden_pairs:
        if first in served and second in served:
            found = message(KERNEL, "violation.forbidden-pairs", engineer_id=spec.id, first=first, second=second)
            yield Violation(found, engineer_id=spec.id)
    opening = route.visits[0].order_id if route.visits else None
    if spec.first_visit is not None and opening not in (None, spec.first_visit):
        found = message(KERNEL, "violation.first-visit", engineer_id=spec.id, order_id=spec.first_visit)
        yield Violation(found, order_id=spec.first_visit, engineer_id=spec.id)
    limit = spec.max_distance_m
    if limit is not None and route.distance_m > limit:
        found = message(KERNEL, "violation.range", engineer_id=spec.id, distance_m=route.distance_m, max_m=limit)
        yield Violation(found, engineer_id=spec.id)


def _capacity(orders: Sequence[OrderSpec], spec: RouteSpec) -> Iterator[Violation]:
    used: dict[str, int] = {}
    for order in orders:
        for kind, amount in order.demand.items():
            used[kind] = used.get(kind, 0) + amount
            need, have = used[kind], spec.capacity.get(kind, 0)
            if need > have:
                params = {"order_id": order.id, "engineer_id": spec.id, "kind": kind, "need": need, "have": have}
                yield Violation(message(KERNEL, "violation.capacity", **params), order_id=order.id, engineer_id=spec.id)


def _timing(route: Route, orders: Sequence[OrderSpec], spec: RouteSpec) -> Iterator[Violation]:
    engineer_id = route.engineer_id
    for visit, order in zip(route.visits, orders, strict=True):
        if order.window and visit.start > order.window.end:
            late = visit.start - order.window.end
            found = message(KERNEL, "violation.order-window", order_id=order.id, start=visit.start, late_min=late)
            yield Violation(found, order_id=order.id, engineer_id=engineer_id)
        if spec.window and visit.finish > spec.window.end:
            over = visit.finish - spec.window.end
            found = message(KERNEL, "violation.route-window", engineer_id=engineer_id, order_id=order.id, over_min=over)
            yield Violation(found, order_id=order.id, engineer_id=engineer_id)
