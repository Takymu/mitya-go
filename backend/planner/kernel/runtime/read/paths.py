"""kernel.paths: линии маршрутов плана, объезды и признак оценки отрезков для карты."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import TypeVar

from planner.kernel.api import Line
from planner.kernel.changes import Actor
from planner.kernel.records import DEPARTED, INTERRUPTED, Engineer, Order, Point, PositionFact, Route, StatusFact, Visit
from planner.kernel.runtime.commands import Rejected
from planner.kernel.runtime.day import schedule
from planner.kernel.runtime.read.plan import mode_of, open_plan
from planner.kernel.runtime.view import Runtime, RuntimeView
from planner.kernel.views import Detour, PathsArgs, PathsView, PlanRef

Fact = TypeVar("Fact", StatusFact, PositionFact)


def read(runtime: Runtime, actor: Actor, args: PathsArgs) -> PathsView | Rejected:
    """view.traced по маршрутам плана и объезды до planned_from; без плана пусто; day.missing, plan.missing."""
    view = open_plan(runtime, actor, args.day_id, args.plan_id)
    if isinstance(view, Rejected):
        return view
    if view.plan is None:
        return PathsView(plan=None, legs={})
    routes = schedule(runtime, view.records, view.plan).routes
    until_s = view.plan.planned_from * 60
    marks = _by_engineer(view.all(PositionFact), until_s)
    drawn = {
        engineer_id: _legs(view, route, marks.get(engineer_id, []))
        for engineer_id, route in routes.items()
        if route.visits and (args.engineer_ids is None or engineer_id in args.engineer_ids)
    }
    traced = {engineer_id: legs for engineer_id, legs in drawn.items() if legs is not None}
    detours = {
        engineer_id: _detours(view, engineer_id, routes.get(engineer_id), statuses, marks.get(engineer_id, []))
        for engineer_id, statuses in _by_engineer(view.all(StatusFact), until_s).items()
        if args.engineer_ids is None or engineer_id in args.engineer_ids
    }
    return PathsView(
        plan=PlanRef(id=view.plan.id, version=view.plan.version),
        legs={engineer_id: lines for engineer_id, (lines, _) in traced.items()},
        detours={engineer_id: found for engineer_id, found in detours.items() if found},
        estimated={engineer_id: flags for engineer_id, (_, flags) in traced.items()},
    )


def _legs(
    view: RuntimeView, route: Route, marks: list[PositionFact]
) -> tuple[tuple[Line, ...], tuple[bool, ...]] | None:
    """Отрезки замороженных визитов от старта дня, к первому оставшемуся от положения сборки; без старта не рисуется."""
    engineer = view.get(Engineer, route.engineer_id)
    if engineer is None:
        return None
    points = tuple(_point(view, visit.order_id) for visit in route.visits)
    done = sum(visit.frozen for visit in route.visits)
    first = view.start_point(engineer) if done else None
    past = (first.point if first else None, *points[:done]) if done else ()
    rest = (_position(view, engineer, route.visits[:done], marks), *points[done:]) if done < len(points) else ()
    if None in past + rest:
        return None
    mode = mode_of(view, engineer)
    lines, flags = view.traced(mode, past) if past else ((), ())
    more, guessed = view.traced(mode, rest) if rest else ((), ())
    return lines + more, flags + guessed


def _detours(
    view: RuntimeView, engineer_id: str, route: Route | None, statuses: list[StatusFact], marks: list[PositionFact]
) -> tuple[Detour, ...]:
    """Поездки, прерванные до planned_from, с отметкой положения после последнего выполненного до них визита."""
    engineer = view.get(Engineer, engineer_id)
    if engineer is None:
        return ()
    done = tuple(visit for visit in route.visits if visit.frozen) if route else ()
    stops = (fact for index, fact in enumerate(statuses) if _turned(statuses[:index], fact))
    found = (_detour(view, engineer, done, marks, stop.at_s) for stop in stops)
    return tuple(detour for detour in found if detour is not None)


def _turned(before: list[StatusFact], fact: StatusFact) -> bool:
    """Прерван путь, а не визит на месте: у заявки до прерывания нет статусов или последний из них departed."""
    own = [earlier.status for earlier in before if earlier.order_id == fact.order_id]
    return fact.status == INTERRUPTED and (not own or own[-1] == DEPARTED)


def _detour(
    view: RuntimeView, engineer: Engineer, done: tuple[Visit, ...], marks: list[PositionFact], at_s: int
) -> Detour | None:
    """Точка разворота это последняя отметка до at_s после конца выполненных визитов, линия от последнего из них."""
    before = tuple(visit for visit in done if visit.finish * 60 <= at_s)
    since_s = before[-1].finish * 60 if before else -1
    seen = [mark.point for mark in marks if since_s < mark.at_s <= at_s]
    if not seen:
        return None
    start = _position(view, engineer, before, []) or seen[-1]
    return Detour(at_s=at_s, point=seen[-1], line=view.path(mode_of(view, engineer), (start, seen[-1]))[0])


def _position(view: RuntimeView, engineer: Engineer, done: Sequence[Visit], marks: list[PositionFact]) -> Point | None:
    """Положение как в состоянии сборки: отметка после конца визитов done, иначе точка последнего, иначе старт дня."""
    end_s = done[-1].finish * 60 if done else -1
    after = [mark for mark in marks if mark.at_s > end_s]
    if after:
        return after[-1].point
    if done:
        return _point(view, done[-1].order_id)
    start = view.start_point(engineer)
    return start.point if start else None


def _by_engineer(facts: Iterable[Fact], until_s: int) -> dict[str, list[Fact]]:
    """Факты до секунды until_s по инженерам в порядке времени."""
    grouped: dict[str, list[Fact]] = {}
    for fact in sorted((fact for fact in facts if fact.at_s <= until_s), key=_at):
        grouped.setdefault(fact.engineer_id, []).append(fact)
    return grouped


def _point(view: RuntimeView, order_id: str) -> Point | None:
    order = view.get(Order, order_id)
    return order.point if order else None


def _at(fact: StatusFact | PositionFact) -> int:
    return fact.at_s
