"""Решение экземпляра движком OR-Tools."""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from ortools.constraint_solver import pywrapcp, routing_enums_pb2

from planner.kernel.api import Progress, View
from planner.kernel.messages import message
from planner.kernel.vocabulary import Instance, Solution

from .model import Model, build

PROGRESS_PERIOD_S = 0.25
PROBE_SHARE = 0.2


@dataclass(frozen=True)
class OrToolsEngine:
    """Движок OR-Tools по протоколу Engine."""

    def solve(self, instance: Instance, progress: Progress, view: View) -> Solution:
        """Лучший найденный порядок заявок; ход в progress, отмена по view.cancel, бюджет из view.kernel."""
        deadline = time.monotonic() + view.kernel.time_limit_s
        seed = instance.initial if any(instance.initial.values()) else probe(instance, view, deadline)
        found = search(instance, (seed,), progress, view, deadline)
        if found is None:
            raise ValueError(message("engine-ortools", "no-solution"))
        routes, cost = found
        return Solution(instance_id=instance.id, routes=routes, cost=cost)


def probe(instance: Instance, view: View, deadline: float) -> dict[str, tuple[str, ...]]:
    """Сначала аварии: короткий поиск только по заявкам старшего ранга, если ранги различаются."""
    # С частичного старта локальный поиск добавляет заявки по одной. При коротком
    # бюджете на крупной смене выгоднее сразу построить полное начальное решение.
    # Приоритеты по-прежнему заданы ценами пропуска. Явный initial сохраняется.
    if len(instance.orders) > 10 * view.kernel.time_limit_s:
        return {}
    top = min((spec.rank for spec in instance.orders), default=0)
    if all(spec.rank == top for spec in instance.orders):
        return {}
    urgent = instance.model_copy(update={"orders": tuple(spec for spec in instance.orders if spec.rank == top)})
    share = time.monotonic() + PROBE_SHARE * (deadline - time.monotonic())
    found = search(urgent, (urgent.initial,), lambda solution: None, view, share)
    return found[0] if found else {}


def search(
    instance: Instance,
    seeds: Sequence[Mapping[str, Sequence[str]]],
    progress: Progress,
    view: View,
    deadline: float,
) -> tuple[dict[str, tuple[str, ...]], int | None] | None:
    """Маршруты и цена лучшего решения до deadline со старта с первого годного seed; None, если решения нет."""
    model = build(instance)
    if model is None:
        return {}, None
    routing = model.routing
    track = _tracker(instance, model, progress, view)
    routing.AddAtSolutionCallback(track)
    parameters = _parameters(deadline - time.monotonic())
    found = _solve(model, seeds, parameters)
    if found is None:
        return None
    return model.sequences(lambda index: found.Value(routing.NextVar(index))), found.ObjectiveValue()


def _tracker(instance: Instance, model: Model, progress: Progress, view: View):
    started = time.monotonic()
    best = {"cost": None, "improved": started, "sent": float("-inf")}
    routing = model.routing

    def at_solution() -> None:
        now = time.monotonic()
        cost = routing.CostVar().Value()
        if best["cost"] is None or cost < best["cost"]:
            best.update(cost=cost, improved=now)
            if now - best["sent"] >= PROGRESS_PERIOD_S:
                best["sent"] = now
                routes = model.sequences(lambda index: routing.NextVar(index).Value())
                progress(Solution(instance_id=instance.id, routes=routes, cost=cost))
        if view.cancel.is_set() or now - best["improved"] >= view.kernel.no_improve_s:
            routing.solver().FinishCurrentSearch()

    return at_solution


def _parameters(seconds: float):
    parameters = pywrapcp.DefaultRoutingSearchParameters()
    parameters.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.LOCAL_CHEAPEST_INSERTION
    parameters.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    parameters.time_limit.FromMilliseconds(max(1, int(seconds * 1000)))
    return parameters


def _solve(model: Model, seeds: Sequence[Mapping[str, Sequence[str]]], parameters):
    routing = model.routing
    for seed in seeds:
        initial = model.indices(seed)
        start = routing.ReadAssignmentFromRoutes(initial, True) if any(initial) else None
        found = routing.SolveFromAssignmentWithParameters(start, parameters) if start is not None else None
        if found is not None:
            return found
    return routing.SolveWithParameters(parameters)
