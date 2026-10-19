"""Перевод экземпляра словаря в модель маршрутизации OR-Tools."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

import numpy as np
from ortools.constraint_solver import pywrapcp

from planner.kernel.vocabulary import DAY_MIN, Instance, Matrix, OrderSpec, RouteSpec

HORIZON = DAY_MIN


@dataclass(frozen=True)
class Model:
    """Модель OR-Tools: узлы менеджера это заявки, затем старты маршрутов, затем общий фиктивный конец."""

    routing: pywrapcp.RoutingModel
    manager: pywrapcp.RoutingIndexManager
    orders: tuple[OrderSpec, ...]
    routes: tuple[RouteSpec, ...]

    def sequences(self, next_of: Callable[[int], int]) -> dict[str, tuple[str, ...]]:
        """Порядок заявок каждого маршрута по функции следующего индекса."""
        found = {}
        for vehicle, spec in enumerate(self.routes):
            index, visits = next_of(self.routing.Start(vehicle)), []
            while not self.routing.IsEnd(index):
                visits.append(self.orders[self.manager.IndexToNode(index)].id)
                index = next_of(index)
            found[spec.id] = tuple(visits)
        return found

    def indices(self, seed: Mapping[str, Sequence[str]]) -> list[list[int]]:
        """Стартовое решение в индексах модели; заявки вне модели пропускаются."""
        node = {spec.id: position for position, spec in enumerate(self.orders)}
        return [
            [self.manager.NodeToIndex(node[order_id]) for order_id in seed.get(spec.id, ()) if order_id in node]
            for spec in self.routes
        ]


def build(instance: Instance) -> Model | None:
    """Модель со всеми пунктами словаря или None, если ставить нечего."""
    orders = tuple(spec for spec in instance.orders if spec.allowed != ())
    routes = instance.routes
    if not orders or not routes:
        return None
    nodes = [*(spec.node for spec in orders), *(spec.start_node for spec in routes)]
    end = len(nodes)
    manager = pywrapcp.RoutingIndexManager(end + 1, len(routes), list(range(len(orders), end)), [end] * len(routes))
    routing = pywrapcp.RoutingModel(manager)
    model = Model(routing, manager, orders, routes)
    service = np.array([*(spec.service_min for spec in orders), *([0] * (len(routes) + 1))])
    transits = {
        mode: routing.RegisterTransitMatrix((_padded(instance.travel[mode].time_min, nodes) + service[:, None]).tolist())
        for mode in dict.fromkeys(spec.mode for spec in routes)
    }
    by_route = [transits[spec.mode] for spec in routes]
    routing.AddDimensionWithVehicleTransits(by_route, HORIZON, HORIZON, False, "time")
    _add_costs(model, instance, nodes)
    _add_pairs(model, instance)
    _add_orders(model)
    _add_times(model)
    _add_breaks(model)
    _add_capacities(model)
    _add_load_spread(model, instance, by_route)
    return model


def _padded(matrix: Matrix, nodes: Sequence[int]) -> np.ndarray:
    size = len(nodes) + 1
    padded = np.zeros((size, size), dtype=np.int64)
    padded[:-1, :-1] = np.asarray(matrix, dtype=np.int64)[np.ix_(nodes, nodes)]
    return padded


def _add_costs(model: Model, instance: Instance, nodes: Sequence[int]) -> None:
    routing = model.routing
    registered: dict[str, int] = {}
    for vehicle, spec in enumerate(model.routes):
        if spec.mode not in registered:
            cost = sum(instance.per_m.values()) * _padded(instance.travel[spec.mode].distance_m, nodes)
            for leg in instance.legs:
                if leg.mode in (None, spec.mode):
                    cost += _padded(leg.matrix, nodes)
            registered[spec.mode] = routing.RegisterTransitMatrix(cost.tolist())
        routing.SetArcCostEvaluatorOfVehicle(registered[spec.mode], vehicle)
        routing.SetFixedCostOfVehicle(sum(spec.fixed.values()), vehicle)


def _add_pairs(model: Model, instance: Instance) -> None:
    column = {spec.id: node for node, spec in enumerate(model.orders)}
    price = {route.id: [0] * (len(model.orders) + len(model.routes) + 1) for route in model.routes}
    for pair in instance.pairs:
        if pair.route in price and pair.order in column:
            price[pair.route][column[pair.order]] += sum(pair.price.values())
    if not any(any(prices) for prices in price.values()):
        return
    routing = model.routing
    transits = [routing.RegisterUnaryTransitVector(price[route.id]) for route in model.routes]
    routing.AddDimensionWithVehicleTransits(transits, 0, max(sum(prices) for prices in price.values()), True, "pair")
    pairs = routing.GetDimensionOrDie("pair")
    for vehicle in range(len(model.routes)):
        pairs.SetSpanCostCoefficientForVehicle(1, vehicle)


def _add_orders(model: Model) -> None:
    routing = model.routing
    vehicle = {route.id: number for number, route in enumerate(model.routes)}
    for node, spec in enumerate(model.orders):
        index = model.manager.NodeToIndex(node)
        if spec.drop:
            routing.AddDisjunction([index], sum(spec.drop.values()))
        if spec.allowed is not None:
            routing.VehicleVar(index).SetValues([-1, *(vehicle[id] for id in spec.allowed if id in vehicle)])


def _add_times(model: Model) -> None:
    routing = model.routing
    times = routing.GetDimensionOrDie("time")
    for node, spec in enumerate(model.orders):
        index = model.manager.NodeToIndex(node)
        if spec.window is not None:
            times.CumulVar(index).SetRange(spec.window.start, spec.window.end)
        if spec.soft_upper is not None:
            times.SetCumulVarSoftUpperBound(index, spec.soft_upper.at, spec.soft_upper.per_min)
    for vehicle, spec in enumerate(model.routes):
        if spec.window is not None:
            times.CumulVar(routing.Start(vehicle)).SetValue(spec.window.start)
            times.CumulVar(routing.End(vehicle)).SetMax(spec.window.end)
        if spec.soft_end is not None:
            times.SetCumulVarSoftUpperBound(routing.End(vehicle), spec.soft_end.at, spec.soft_end.per_min)
        first = next((node for node, order in enumerate(model.orders) if order.id == spec.first_visit), None)
        if first is not None:
            routing.NextVar(routing.Start(vehicle)).SetValues([model.manager.NodeToIndex(first), routing.End(vehicle)])


def _add_load_spread(model: Model, instance: Instance, transits: Sequence[int]) -> None:
    if not instance.load_spread:
        return
    routing = model.routing
    capacity = HORIZON + max(spec.initial_load_min for spec in model.routes)
    routing.AddDimensionWithVehicleTransits(transits, 0, capacity, False, "load")
    load = routing.GetDimensionOrDie("load")
    for vehicle, spec in enumerate(model.routes):
        load.CumulVar(routing.Start(vehicle)).SetValue(spec.initial_load_min)
    load.SetGlobalSpanCostCoefficient(sum(instance.load_spread.values()))


def _add_breaks(model: Model) -> None:
    routing = model.routing
    times = routing.GetDimensionOrDie("time")
    visit = [model.orders[node].service_min if node < len(model.orders) else 0 for node in _nodes(model)]
    for vehicle, spec in enumerate(model.routes):
        rule = spec.break_rule
        earliest = max(rule.earliest, spec.window.start if spec.window else 0) if rule else 0
        if rule is None or earliest > rule.latest:
            continue
        rest = routing.solver().FixedDurationIntervalVar(earliest, rule.latest, rule.minutes, False, spec.id)
        times.SetBreakIntervalsOfVehicle([rest], vehicle, visit)


def _nodes(model: Model) -> list[int]:
    return [model.manager.IndexToNode(index) for index in range(model.routing.Size())]


def _add_capacities(model: Model) -> None:
    routing = model.routing
    for kind in sorted({kind for spec in model.orders for kind in spec.demand}):
        demand = [*(spec.demand.get(kind, 0) for spec in model.orders), *([0] * (len(model.routes) + 1))]
        capacities = [spec.capacity.get(kind, 0) for spec in model.routes]
        transit = routing.RegisterUnaryTransitVector(demand)
        routing.AddDimensionWithVehicleCapacity(transit, 0, capacities, True, f"capacity:{kind}")
