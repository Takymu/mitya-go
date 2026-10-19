"""Валидатор базы (Б6): плановое расписание, нарушения и цена по ярусам из сведённого словаря, без core/validate."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence

from planner.kernel.api import Nodes
from planner.kernel.evaluation import Evaluation, Metric
from planner.kernel.messages import Message
from planner.kernel.records import DayState, Route
from planner.kernel.runtime.loader import Registry, Scope
from planner.kernel.vocabulary import Instance, Solution


def evaluate(
    routes: Mapping[str, Sequence[str]],
    instance: Instance,
    nodes: Nodes,
    state: DayState,
    only: Collection[str] | None = None,
    previous: Evaluation | None = None,
) -> Evaluation:
    """Времена, unassigned, cost, base_metrics, kernel.violation.<feature> и .past; маршруты вне only из previous."""
    raise NotImplementedError


def cost(routes: Mapping[str, Route], instance: Instance, nodes: Nodes) -> dict[str, int]:
    """Цена по ярусам instance.tiers из времён валидатора, по образцу validator_cost в rust_solver.py."""
    raise NotImplementedError


def base_metrics(routes: Mapping[str, Route], instance: Instance) -> tuple[Metric, ...]:
    """Показатели без правил ТЗ: kernel.placed, kernel.engineers (count), kernel.distance (m), kernel.time (min)."""
    raise NotImplementedError


def admit(solution: Solution, instance: Instance) -> Mapping[str, tuple[str, ...]] | Message:
    """Маршруты ответа любого движка после solution_problem или его причина kernel.solution.*."""
    raise NotImplementedError


def with_plugins(evaluation: Evaluation, registry: Registry, scope: Scope) -> Evaluation:
    """Оценка с нарушениями checks и показателями metrics всех включённых плагинов по порядку конфига."""
    raise NotImplementedError
