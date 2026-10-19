"""kernel.compare: сравнение двух планов для Анализа, карточки решения и приложения инженера."""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Iterable, Mapping, Sequence
from itertools import groupby
from typing import Literal

from planner.kernel import KERNEL
from planner.kernel.changes import Actor
from planner.kernel.evaluation import Evaluation, Metric, Violation
from planner.kernel.messages import message
from planner.kernel.records import Engineer, Plan, Route, Visit
from planner.kernel.runtime import day
from planner.kernel.runtime.commands import Rejected
from planner.kernel.runtime.view import Runtime
from planner.kernel.views import ChangeKind, CompareArgs, CompareView, Flow, MetricDelta, PlanRef, VisitChange

Placed = Mapping[str, tuple[str, Visit]]
Verdict = Literal["better", "worse", "same"]
NOWHERE: tuple[None, None] = (None, None)


def read(runtime: Runtime, actor: Actor, args: CompareArgs) -> CompareView | Rejected:
    """Оценки A и B, разница показателей по better, нарушения, поток заявок, изменения от shift_min; plan.missing."""
    a, b = _find(runtime, args.a), _find(runtime, args.b)
    if a is None or b is None:
        return Rejected(reasons=(message(KERNEL, "plan.missing", plan=args.a if a is None else args.b),))
    before, after = _schedule(runtime, a), _schedule(runtime, b)
    placed_a, placed_b = _placed(before), _placed(after)
    orders = tuple(dict.fromkeys([*placed_a, *placed_b, *before.unassigned, *after.unassigned]))
    reordered = _reordered(before, after)
    found = (_change(order_id, placed_a, placed_b, order_id in reordered, args.shift_min) for order_id in orders)
    visits = tuple(sorted((item for item in found if item is not None), key=lambda item: item.order_id))
    counted = tuple(item for item in visits if item.kind != "reordered")
    return CompareView(
        a=PlanRef(id=a.id, version=a.version),
        b=PlanRef(id=b.id, version=b.version),
        metrics=_metrics(before.metrics, after.metrics),
        violations_added=_missing(after.violations, before.violations),
        violations_resolved=_missing(before.violations, after.violations),
        flows=_flows(orders, placed_a, placed_b),
        visits=visits,
        changes=len(counted),
        orders=len(orders),
        engineers=len(_engineers(runtime, a) | _engineers(runtime, b)),
        touched=tuple(sorted({engineer for item in counted for engineer in (item.source, item.target) if engineer})),
    )


def _missing(violations: Sequence[Violation], other: Sequence[Violation]) -> tuple[Violation, ...]:
    """Нарушения, которых нет в other; сравнение без чисел в параметрах, они меняются от плана к плану."""
    known = {_identity(item) for item in other}
    return tuple(item for item in violations if _identity(item) not in known)


def _identity(violation: Violation) -> tuple[object, ...]:
    named = sorted((key, value) for key, value in violation.message.params.items() if isinstance(value, str))
    return violation.message.key, violation.order_id, violation.engineer_id, tuple(named)


def _find(runtime: Runtime, plan_id: str) -> Plan | None:
    plans = (runtime.store.records(item.id).get(Plan, plan_id) for item in runtime.store.days())
    return next((plan for plan in plans if plan is not None), None)


def _schedule(runtime: Runtime, plan: Plan) -> Evaluation:
    """Под QUEUE: оценка при промахе кэша не затирает расписание, которое команда ещё не записала."""
    with day.QUEUE:
        return day.schedule(runtime, runtime.store.records(plan.day_id, plan.id), plan)


def _engineers(runtime: Runtime, plan: Plan) -> set[str]:
    return {engineer.id for engineer in runtime.store.records(plan.day_id, plan.id).all(Engineer)}


def _placed(evaluation: Evaluation) -> dict[str, tuple[str, Visit]]:
    """Заявка -> инженер и визит планового расписания."""
    routes = evaluation.routes.items()
    return {visit.order_id: (engineer_id, visit) for engineer_id, route in routes for visit in route.visits}


def _reordered(before: Evaluation, after: Evaluation) -> set[str]:
    """Заявки инженера, которые выпадают хотя бы из одного наибольшего общего порядка его маршрутов в A и B."""
    return {
        order_id
        for engineer_id, route in before.routes.items()
        for order_id in _off_order(route, after.routes.get(engineer_id))
    }


def _off_order(route: Route, other: Route | None) -> set[str]:
    places = {visit.order_id: index for index, visit in enumerate(other.visits if other else ())}
    common = {visit.order_id: places[visit.order_id] for visit in route.visits if visit.order_id in places}
    longest = _increasing(common.values())
    return {order_id for order_id in common if _increasing(_without(common, order_id)) == longest}


def _without(common: Mapping[str, int], order_id: str) -> Iterable[int]:
    return (place for other_id, place in common.items() if other_id != order_id)


def _increasing(places: Iterable[int]) -> int:
    """Длина наибольшей возрастающей подпоследовательности."""
    tails: list[int] = []
    for place in places:
        index = bisect_left(tails, place)
        tails[index : index + 1] = [place]
    return len(tails)


def _change(order_id: str, placed_a: Placed, placed_b: Placed, reordered: bool, shift_min: int) -> VisitChange | None:
    source, before = placed_a.get(order_id, NOWHERE)
    target, after = placed_b.get(order_id, NOWHERE)
    shift = abs(after.start - before.start) if before and after and not after.frozen else 0
    kind = _kind(source, target, shift, reordered, shift_min)
    if kind is None:
        return None
    return VisitChange(order_id=order_id, kind=kind, source=source, target=target, before=before, after=after)


def _kind(source: str | None, target: str | None, shift: int, reordered: bool, shift_min: int) -> ChangeKind | None:
    """Передача, постановка, снятие; у того же инженера сдвиг от shift_min, иначе смена порядка."""
    if source is None and target is None:
        return None
    if source is None:
        return "placed"
    if target is None:
        return "dropped"
    if source != target:
        return "moved"
    if shift and shift >= shift_min:
        return "shifted"
    return "reordered" if reordered else None


def _flows(orders: Iterable[str], placed_a: Placed, placed_b: Placed) -> tuple[Flow, ...]:
    """Заявки по парам (инженер в A, инженер в B), не поставленные последними."""

    def pair(order_id: str) -> tuple[str | None, str | None]:
        return placed_a.get(order_id, NOWHERE)[0], placed_b.get(order_id, NOWHERE)[0]

    def rank(order_id: str) -> tuple[bool, str, bool, str]:
        source, target = pair(order_id)
        return source is None, source or "", target is None, target or ""

    grouped = groupby(sorted(orders, key=rank), key=pair)
    return tuple(Flow(source=source, target=target, orders=tuple(items)) for (source, target), items in grouped)


def _metrics(before: Sequence[Metric], after: Sequence[Metric]) -> tuple[MetricDelta, ...]:
    """Показатели A и B по ключу в порядке A, затем новые B; подпись, единица и better из описания показателя."""
    values_a = {metric.key: metric.value for metric in before}
    values_b = {metric.key: metric.value for metric in after}
    defined = {metric.key: metric for metric in (*before, *after)}
    return tuple(_delta(metric, values_a.get(key), values_b.get(key)) for key, metric in defined.items())


def _delta(metric: Metric, a: float | None, b: float | None) -> MetricDelta:
    delta = None if a is None or b is None else b - a
    return MetricDelta(
        key=metric.key,
        label=metric.label,
        unit=metric.unit,
        better=metric.better,
        a=a,
        b=b,
        delta=delta,
        verdict=None if delta is None or metric.better is None else _verdict(delta, metric.better == "higher"),
    )


def _verdict(delta: float, higher: bool) -> Verdict:
    if delta == 0:
        return "same"
    return "better" if (delta > 0) == higher else "worse"
