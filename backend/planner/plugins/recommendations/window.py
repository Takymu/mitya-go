"""Ближайшее другое окно клиента сегодня: вставка в незамороженную часть маршрута плана без нарушений валидатора."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import islice

from planner.kernel.api import View
from planner.kernel.changes import Put
from planner.kernel.evaluation import Evaluation
from planner.kernel.messages import Message, message
from planner.kernel.records import Order, Plan

ID = "recommendations"
URGENT = "urgent"
SELECTED = "selected"

Window = tuple[int, int]


@dataclass(frozen=True)
class Found:
    """Найденное окно: инженер, начало работы, место по цели плана, маршруты со вставкой и прирост пути в метрах."""

    window: Window
    engineer_id: str
    start: int
    rank: tuple[int, ...]
    routes: Mapping[str, tuple[str, ...]]
    added_m: int


def waiting(order_id: str, view: View) -> bool:
    """Заявка ждёт в пуле дня и не стоит ни в маршрутах плана вида, ни в маршрутах выбранного плана дня."""
    plans = [plan for plan in view.all(Plan) if plan.status == SELECTED] + ([view.plan] if view.plan else [])
    return order_id in view.day.pool and not any(order_id in route for plan in plans for route in plan.routes.values())


def displaced(order_id: str, view: View) -> Message | None:
    """Причина, по которой заявка не ждёт вне плана: её нет в дне, она уже в плане или закрыта; иначе None."""
    if view.get(Order, order_id) is None:
        return message(ID, "unknown", order=order_id)
    return None if waiting(order_id, view) else message(ID, "not-displaced", order=order_id)


def nearest(order_id: str, windows: Sequence[Window], now: int, view: View) -> Found | Message:
    """Ближайшее окно из windows не раньше now с годной вставкой и в нём лучшая по цели плана, иначе причина."""
    found = offers(order_id, windows, now, view, 1)
    return found if isinstance(found, Message) else found[0]


def offers(
    order_id: str, windows: Sequence[Window], now: int, view: View, limit: int, original: bool = False
) -> list[Found] | Message:
    """До limit окон в порядке others(), в каждом лучшая по цели плана вставка, иначе причина."""
    problem = displaced(order_id, view)
    if problem is not None:
        return problem
    if view.plan is None:
        return message(ID, "no-plan")
    order, instance = view.get(Order, order_id), view.instance()
    spec = next((item for item in instance.orders if item.id == order_id), None)
    engineers = [route.id for route in instance.routes if spec and (spec.allowed is None or route.id in spec.allowed)]
    if original and view.plan.parent_id:
        parent = view.get(Plan, view.plan.parent_id)
        engineers = [engineer for engineer in engineers if not parent or order_id not in parent.routes.get(engineer, ())]
    if not engineers:
        return message(ID, "no-engineer")
    if view.evaluate(view.plan.routes).violations:
        return message(ID, "plan-violations")
    bases = {engineer_id: view.evaluate(view.plan.routes, only={engineer_id}) for engineer_id in engineers}
    candidates = windows if original else others(order, windows, now)
    cheapest = (_cheapest(order, window, engineers, bases, view) for window in candidates)
    return list(islice(filter(None, cheapest), limit)) or message(ID, "today.none")


def agreed_order(order: Order, window: Window) -> Order:
    """Заявка с окном клиента window."""
    return replace(order, fields={**order.fields, "window_start": window[0], "window_end": window[1]})


def metric_changes(order_id: str, found: Found, view: View) -> dict[str, float | None]:
    """Разница всех показателей плана со вставкой found и без неё; None, если показателя нет на одной из сторон."""
    before = {metric.key: metric.value for metric in view.evaluate(view.plan.routes).metrics}
    evaluation = view.evaluate(found.routes, (Put(agreed_order(view.get(Order, order_id), found.window)),))
    after = {metric.key: metric.value for metric in evaluation.metrics}
    return {
        key: after[key] - before[key] if key in before and key in after else None for key in {**before, **after}
    }


def others(order: Order, windows: Sequence[Window], now: int) -> list[Window]:
    """Окна, кроме своего, не раньше now (у аварии и не раньше своего), ближе к своему первыми, при равенстве позднее."""
    own = order.fields.get("window_start")
    if own is None or order.fields.get("window_end") is None:
        return []
    earliest = max(now, own if order.fields.get("priority") == URGENT else 0)
    fitting = (window for window in windows if window[0] != own and window[0] >= earliest)
    return sorted(fitting, key=lambda window: (abs(window[0] - own), window[0] < own))


def _cheapest(
    order: Order, window: Window, engineers: Sequence[str], bases: Mapping[str, Evaluation], view: View
) -> Found | None:
    draft = Put(agreed_order(order, window))
    options = [
        found
        for engineer_id in engineers
        for found in _insertions(order.id, engineer_id, window, draft, bases[engineer_id], view)
    ]
    return min(options, key=lambda found: found.rank, default=None)


def _insertions(
    order_id: str, engineer_id: str, window: Window, draft: Put, base: Evaluation, view: View
) -> Iterator[Found]:
    route = view.plan.routes.get(engineer_id, ())
    state = view.day.engineers.get(engineer_id)
    before = base.routes.get(engineer_id)
    for position in range(len(state.done) if state else 0, len(route) + 1):
        routes = {**view.plan.routes, engineer_id: (*route[:position], order_id, *route[position:])}
        evaluation = view.evaluate(routes, (draft,), only={engineer_id})
        if all(violation in base.violations for violation in evaluation.violations):
            if view.evaluate(routes, (draft,)).violations:
                continue
            after = evaluation.routes[engineer_id]
            start = next(visit.start for visit in after.visits if visit.order_id == order_id)
            cost = (evaluation.cost.get(tier, 0) - base.cost.get(tier, 0) for tier in view.kernel.tiers)
            added_m = after.distance_m - (before.distance_m if before else 0)
            yield Found(window, engineer_id, start, (*cost, int(not route), added_m), routes, added_m)
