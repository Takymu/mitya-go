"""Первая допустимая вставка в конец маршрута; допустимость даёт только валидатор базы."""

from __future__ import annotations

import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import TypeVar

from planner.kernel.api import Progress, View
from planner.kernel.evaluation import Violation
from planner.kernel.records import Engineer, Order
from planner.kernel.vocabulary import Instance, OrderSpec, RouteSpec, Solution

DUPLICATE = "kernel.violation.duplicate"
S = TypeVar("S", OrderSpec, RouteSpec)


@dataclass(frozen=True)
class BaselineEngine:
    """Базовый вариант по протоколу Engine: порядок заявок не оптимизируется."""

    def solve(self, instance: Instance, progress: Progress, view: View) -> Solution:
        """Заявки в порядке поступления до бюджета или отмены, каждая первому маршруту без нарушений с ней в конце."""
        deadline = time.monotonic() + view.kernel.time_limit_s
        done = {key: tuple(visit.order_id for visit in item.done) for key, item in view.day.engineers.items()}
        routes: dict[str, tuple[str, ...]] = {spec.id: () for spec in arrived(instance.routes, view.all(Engineer))}
        for spec in arrived(instance.orders, view.all(Order)):
            if view.cancel.is_set() or time.monotonic() >= deadline:
                break
            taker = first_taker(routes, done, spec.id, view)
            if taker is not None:
                routes[taker] += (spec.id,)
        return Solution(instance_id=instance.id, routes=routes)


def first_taker(
    routes: Mapping[str, tuple[str, ...]], done: Mapping[str, tuple[str, ...]], order_id: str, view: View
) -> str | None:
    """Первый маршрут без нарушений валидатора с заявкой в конце; одна оценка всех маршрутов после визитов дня."""
    trial = {key: (*done.get(key, ()), *order_ids, order_id) for key, order_ids in routes.items()}
    violations = view.evaluate(trial).violations
    if any(refuses_everyone(violation, order_id) for violation in violations):
        return None
    refused = {violation.engineer_id for violation in violations}
    return next((engineer_id for engineer_id in routes if engineer_id not in refused), None)


def refuses_everyone(violation: Violation, order_id: str) -> bool:
    """Нарушение заявки без инженера; повтор заявки в пробе нарочно стоит во всех маршрутах и не в счёт."""
    return violation.engineer_id is None and violation.order_id == order_id and violation.message.key != DUPLICATE


def arrived(specs: Sequence[S], records: Iterable[Order | Engineer]) -> list[S]:
    """Заявки или маршруты в порядке, в котором их записи пришли в день; без записи в конце по порядку экземпляра."""
    position = {record.id: index for index, record in enumerate(records)}
    return sorted(specs, key=lambda spec: position.get(spec.id, len(position)))
