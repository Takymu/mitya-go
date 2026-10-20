"""Кому можно отдать заявку: лучшая вставка в маршрут каждого инженера по оценке валидатора."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise, takewhile
from typing import Any

from pydantic import BaseModel, ConfigDict

from planner.kernel import FROZEN, KERNEL
from planner.kernel.api import View
from planner.kernel.evaluation import Evaluation, Violation
from planner.kernel.messages import Message, message
from planner.kernel.records import Engineer, Order, Visit
from planner.kernel.vocabulary import Instance
from planner.plugins.reachability.reach import PLUGIN

TRIALS = 3
NEAREST = 24


class CandidatesArgs(BaseModel):
    """Заявка, которую диспетчер хочет отдать; план и минута запроса из маршрута запроса."""

    model_config = FROZEN

    order_id: str


class Shift(BaseModel):
    """Заявка, у которой перенос сдвигает начало работы."""

    model_config = FROZEN

    order_id: str
    from_start: int
    to_start: int


class Rating(BaseModel):
    """Ярус, балл и число отзывов инженера из запроса rating.engineer; count 0 значит отзывов нет."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    tier: str
    score: float
    count: int


class Candidate(BaseModel):
    """Строка инженера: можно ли отдать и почему нет, позиция, времена, пробег, сдвиги, новый порядок и рейтинг."""

    model_config = FROZEN

    engineer_id: str
    feasible: bool
    reason: Message | None = None
    cause: Message | None = None
    position: int | None = None
    arrive: int | None = None
    start: int | None = None
    added_m: int | None = None
    added_min: int | None = None
    donor_removed_m: int = 0
    total_delta_m: int | None = None
    shifted: tuple[Shift, ...] = ()
    preview: dict[str, tuple[str, ...]] = {}
    rating: Rating | None = None


@dataclass(frozen=True)
class Move:
    """Заявка, прежний инженер и все её бригады, маршруты без неё у прежнего, их оценки и словарь дня."""

    order_id: str
    donor: str | None
    crews: frozenset[str]
    without: Mapping[str, tuple[str, ...]]
    before: Evaluation
    base: Evaluation
    frozen: frozenset[str]
    instance: Instance

    @property
    def removed_m(self) -> int:
        """Сколько метров прежний инженер экономит без заявки."""
        return distance(self.before, self.donor) - distance(self.base, self.donor)


def candidates(args: Mapping[str, Any], view: View) -> tuple[Candidate, ...]:
    """Каждый инженер с лучшей допустимой вставкой или причиной отказа; допустимые первыми по изменению пробега."""
    order_id = args["order_id"]
    if view.get(Order, order_id) is None:
        raise ValueError(message(PLUGIN, "no-order", order_id=order_id))
    routes = walked(view)
    crews = [engineer_id for engineer_id, route in routes.items() if order_id in route]
    donor = crews[0] if crews else None
    without = {**routes, donor: tuple(item for item in routes[donor] if item != order_id)} if donor else routes
    move = Move(
        order_id=order_id,
        donor=donor,
        crews=frozenset(crews),
        without=without,
        before=view.evaluate(routes),
        base=view.evaluate(without),
        frozen=frozenset(visit.order_id for state in view.day.engineers.values() for visit in state.done),
        instance=view.instance(),
    )
    engineers = tuple(view.all(Engineer))
    checked = nearest(engineers, move, view)
    rows = (
        candidate(engineer, move, view, engineer.id in checked).model_copy(update={"rating": rating(engineer.id, view)})
        for engineer in engineers
    )
    return tuple(sorted(rows, key=lambda row: (not row.feasible, row.total_delta_m or 0)))


def rating(engineer_id: str, view: View) -> Rating | None:
    """Живой рейтинг инженера от rating, как в карточке инженера; нет поставщика, отказ или другой ответ: None."""
    try:
        return Rating.model_validate(view.query("rating", "engineer", {"engineer_id": engineer_id}))
    except ValueError:
        return None


def walked(view: View) -> dict[str, tuple[str, ...]]:
    """Маршруты плана с выполненными визитами дня впереди в порядке фактов, как их ждёт валидатор."""
    done = {key: tuple(visit.order_id for visit in state.done) for key, state in view.day.engineers.items()}
    frozen = {order_id for ids in done.values() for order_id in ids}
    planned = view.plan.routes if view.plan else {}
    engineers = dict.fromkeys([*planned, *(key for key, ids in done.items() if ids)])
    return {
        key: (*done.get(key, ()), *(item for item in planned.get(key, ()) if item not in frozen)) for key in engineers
    }


def nearest(engineers: Sequence[Engineer], move: Move, view: View) -> frozenset[str]:
    """Кого проверять валидатором: бригады заявки и NEAREST открытых инженеров с допуском по меньшему крюку."""
    open_ids = [
        engineer.id
        for engineer in engineers
        if not closed(engineer.id, view) and not refused(move.instance, engineer.id, move.order_id)
    ]
    ranked = sorted(open_ids, key=lambda engineer_id: detour(move, engineer_id))
    return frozenset((*move.crews, *ranked[:NEAREST]))


def closed(engineer_id: str, view: View) -> bool:
    """Инженер недоступен до конца дня."""
    state = view.day.engineers.get(engineer_id)
    return state is not None and state.closed


def refused(instance: Instance, engineer_id: str, order_id: str) -> bool:
    """Словарь не даёт инженеру заявку: нет маршрута инженера или он не в списке допущенных."""
    spec = next((item for item in instance.routes if item.id == engineer_id), None)
    order = next((item for item in instance.orders if item.id == order_id), None)
    return spec is None or (order is not None and order.allowed is not None and engineer_id not in order.allowed)


def detour(move: Move, engineer_id: str) -> float:
    """Крюк самой короткой вставки по матрице пробега; без оценки по словарю бесконечность."""
    current = move.without.get(engineer_id, ())
    first = len(tuple(takewhile(move.frozen.__contains__, current)))
    lengths = insertions(move.instance, engineer_id, move.order_id, current, first)
    return lengths[0][0] - path_m(move.instance, engineer_id, current[first:]) if lengths else float("inf")


def candidate(engineer: Engineer, move: Move, view: View, checked: bool) -> Candidate:
    """Строка инженера: самая короткая допустимая вставка после выполненных визитов или отказ самой короткой."""
    blocked = Candidate(engineer_id=engineer.id, feasible=False, donor_removed_m=move.removed_m)
    if move.order_id in move.frozen:
        return blocked.model_copy(update={"reason": message(PLUGIN, "locked")})
    if closed(engineer.id, view):
        return blocked.model_copy(update={"reason": message(PLUGIN, "unavailable")})
    if refused(move.instance, engineer.id, move.order_id):
        reason = message(KERNEL, "violation.allowed", order_id=move.order_id, engineer_id=engineer.id)
        return blocked.model_copy(update={"reason": reason})
    if not checked:
        return blocked.model_copy(update={"reason": message(PLUGIN, "farther")})
    current = move.without.get(engineer.id, ())
    first = len(tuple(takewhile(move.frozen.__contains__, current)))
    only = {engineer.id, *move.crews}
    refused_by: tuple[Violation, ...] = ()
    for position in cheapest(move.instance, engineer.id, move.order_id, current, first):
        sequence = (*current[:position], move.order_id, *current[position:])
        after = view.evaluate({**move.without, engineer.id: sequence}, only=only)
        violations = blocking(after, engineer.id, sequence)
        if not violations and blocking(move.base, engineer.id, current):
            return blocked.model_copy(update={"reason": message(PLUGIN, "no-room")})
        if not violations:
            return placed(engineer.id, position, sequence, after, move)
        refused_by = refused_by or violations
    reason, cause = refusal(refused_by, move.order_id)
    return blocked.model_copy(update={"reason": reason, "cause": cause})


def cheapest(instance: Instance, engineer_id: str, order_id: str, route: Sequence[str], first: int) -> list[int]:
    """Не больше TRIALS позиций вставки по возрастанию пробега; кому заявку не дать по словарю, одна для причины."""
    lengths = insertions(instance, engineer_id, order_id, route, first)
    return [position for _, position in lengths[:TRIALS]] if lengths else [first]


def insertions(
    instance: Instance, engineer_id: str, order_id: str, route: Sequence[str], first: int
) -> list[tuple[int, int]]:
    """Пробег по матрице и позиция каждой вставки после выполненных по возрастанию; не дать по словарю: пусто."""
    order = next((item for item in instance.orders if item.id == order_id), None)
    if order is None or refused(instance, engineer_id, order_id):
        return []
    positions = range(first, len(route) + 1)
    return sorted(
        (path_m(instance, engineer_id, (*route[first:position], order_id, *route[position:])), position)
        for position in positions
    )


def path_m(instance: Instance, engineer_id: str, sequence: Sequence[str]) -> int:
    """Пробег по матрице от старта инженера через заявки sequence."""
    spec = next(item for item in instance.routes if item.id == engineer_id)
    metres, nodes = instance.travel[spec.mode].distance_m, {item.id: item.node for item in instance.orders}
    path = (spec.start_node, *(nodes[item] for item in sequence if item in nodes))
    return sum(metres[here][there] for here, there in pairwise(path))


def placed(engineer_id: str, position: int, sequence: tuple[str, ...], after: Evaluation, move: Move) -> Candidate:
    """Допустимая вставка: времена заявки, прирост пробега и минут, сдвинутые визиты и порядок обоих маршрутов."""
    visit = next(visit for visit in visits(after, engineer_id) if visit.order_id == move.order_id)
    added = distance(after, engineer_id) - distance(move.base, engineer_id)
    minutes = added_minutes(move.base, after, engineer_id)
    touched = [route for route in dict.fromkeys((move.donor, engineer_id)) if route]
    was = {visit.order_id: visit.start for route in touched for visit in visits(move.before, route)}
    preview = {engineer_id: sequence}
    if move.donor and move.donor != engineer_id:
        preview[move.donor] = move.without[move.donor]
    return Candidate(
        engineer_id=engineer_id,
        feasible=True,
        position=position,
        arrive=visit.arrive,
        start=visit.start,
        added_m=added,
        added_min=minutes,
        donor_removed_m=move.removed_m,
        total_delta_m=added - move.removed_m,
        shifted=tuple(
            Shift(order_id=visit.order_id, from_start=was[visit.order_id], to_start=visit.start)
            for route in touched
            for visit in visits(after, route)
            if visit.order_id in was and visit.start != was[visit.order_id]
        ),
        preview=preview,
    )


def blocking(evaluation: Evaluation, engineer_id: str, sequence: Sequence[str]) -> tuple[Violation, ...]:
    """Нарушения маршрута инженера и заявок на нём."""
    return tuple(
        violation
        for violation in evaluation.violations
        if violation.engineer_id == engineer_id or violation.order_id in sequence
    )


def refusal(violations: Sequence[Violation], order_id: str) -> tuple[Message, Message | None]:
    """Причина отказа: своё нарушение заявки, иначе какую заявку сдвинула бы вставка и её нарушение."""
    own = [violation for violation in violations if violation.order_id == order_id]
    found = own[0] if own else violations[0]
    if own or found.order_id is None:
        return found.message, None
    return message(PLUGIN, "pushes", order_id=found.order_id), found.message


def visits(evaluation: Evaluation, engineer_id: str) -> tuple[Visit, ...]:
    """Визиты маршрута инженера в оценке, пусто без маршрута."""
    route = evaluation.routes.get(engineer_id)
    return route.visits if route else ()


def distance(evaluation: Evaluation, engineer_id: str | None) -> int:
    """Пробег маршрута инженера в метрах, 0 без маршрута."""
    route = evaluation.routes.get(engineer_id) if engineer_id else None
    return route.distance_m if route else 0


def end(evaluation: Evaluation, engineer_id: str) -> int:
    """Минута конца маршрута инженера в оценке, 0 без маршрута."""
    route = evaluation.routes.get(engineer_id)
    return route.end if route else 0


def added_minutes(base: Evaluation, after: Evaluation, engineer_id: str) -> int:
    """Прирост рабочих минут: от конца прежнего маршрута, а у пустого прежнего это промежуток нового от выезда."""
    if visits(base, engineer_id):
        return end(after, engineer_id) - end(base, engineer_id)
    return end(after, engineer_id) - visits(after, engineer_id)[0].depart
