"""kernel.day: состояние дня в секунду T для Дня и курсора времени."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from planner.kernel import KERNEL
from planner.kernel.changes import Actor
from planner.kernel.messages import message
from planner.kernel.records import (
    ENGINEER_DELAYED,
    ENGINEER_UNAVAILABLE,
    EVENT_DATA,
    ORDER_ADDED,
    Day,
    EngineerState,
    Event,
    Plan,
    Route,
    Visit,
)
from planner.kernel.runtime import day, store
from planner.kernel.runtime.commands import Rejected, clock_s
from planner.kernel.runtime.view import Runtime
from planner.kernel.views import DayArgs, DayView, EngineerNow, EngineerStatus, PlanRef

Occupation = tuple[EngineerStatus, str | None, int | None]
AWAY_KINDS = (ENGINEER_UNAVAILABLE, ENGINEER_DELAYED)


@dataclass(frozen=True)
class Away:
    """Занятие вне плана: статус, минута смены и минута начала."""

    status: EngineerStatus
    until: int | None
    since: int


def read(runtime: Runtime, actor: Actor, args: DayArgs) -> DayView | Rejected:
    """Вид дня под QUEUE: команда не попадает между снимками записей и не теряет кэш расписания своей версии."""
    with day.QUEUE:
        return _view(runtime, args)


def _view(runtime: Runtime, args: DayArgs) -> DayView | Rejected:
    """day.state_at в at_s или часы дня, занятие по расписанию выбранного плана, view.actual, события; day.missing."""
    records = runtime.store.records(args.day_id)
    found = records.get(Day, args.day_id)
    if found is None:
        return Rejected(reasons=(message(KERNEL, "day.missing", day=args.day_id),))
    clock = clock_s(runtime, found)
    at_s = clock if args.at_s is None else args.at_s
    selected = next((plan for plan in records.all(Plan) if plan.status == day.SELECTED), None)
    planned = {} if selected is None else day.schedule(runtime, records, selected).routes
    state = day.state_at(runtime, args.day_id, at_s)
    events = tuple(sorted((item for item in records.all(Event) if item.at * 60 <= at_s), key=lambda item: item.at))
    later = {item.data["order_id"] for item in records.all(Event) if item.kind == ORDER_ADDED and item.at * 60 > at_s}
    return DayView(
        day_id=args.day_id,
        at_s=at_s,
        clock_s=clock,
        basis=state.basis,
        plan=PlanRef(id=selected.id, version=selected.version) if selected else None,
        pool=tuple(order_id for order_id in state.pool if order_id not in later),
        engineers={
            engineer_id: _now(engineer, planned.get(engineer_id, Route(engineer_id)), events, at_s)
            for engineer_id, engineer in state.engineers.items()
        },
        actual=dict(store.actual_routes(records, at_s)),
        events=events,
    )


def _now(engineer: EngineerState, route: Route, events: Sequence[Event], at_s: int) -> EngineerNow:
    """Занятие по плановому маршруту; его заменяет _away, кроме работы на объекте, начатой не позже ухода."""
    status, order_id, until = _occupation(route.visits, at_s)
    away = _away(engineer, route, events, at_s)
    onsite_from = [visit.start for visit in route.visits if status == "onsite" and visit.order_id == order_id]
    if away is not None and not (onsite_from and onsite_from[0] <= away.since):
        status, until = away.status, away.until
    return EngineerNow(status=status, order_id=order_id, until=until, state=engineer)


def _away(engineer: EngineerState, route: Route, events: Sequence[Event], at_s: int) -> Away | None:
    """Недоступен, задержка или перерыв маршрута в at_s с минутой начала; иначе None."""
    parsed = ((item, EVENT_DATA[item.kind].model_validate(item.data)) for item in events if item.kind in AWAY_KINDS)
    own = [(item.at, item.kind, data) for item, data in parsed if data.engineer_id == engineer.engineer_id]
    closed = next((at for at, kind, _ in own if kind == ENGINEER_UNAVAILABLE), None)
    delayed = _delay([(at, at + data.minutes) for at, kind, data in own if kind == ENGINEER_DELAYED], at_s)
    rest = route.break_span
    if closed is not None:
        return Away("unavailable", None, closed)
    if delayed is not None:
        return delayed
    if rest is not None and rest[0] * 60 <= at_s < rest[1] * 60:
        return Away("break", rest[1], rest[0])
    return None


def _delay(spans: Sequence[tuple[int, int]], at_s: int) -> Away | None:
    """Задержка в at_s от начала до конца цепочки сцепленных задержек; иначе None."""
    since, until = None, -1
    for start, end in spans:
        if start > until:
            since = start
        until = max(until, end)
    return Away("delayed", until, since) if since is not None and at_s < until * 60 else None


def _occupation(visits: Sequence[Visit], at_s: int) -> Occupation:
    """Первый ещё не пройденный этап визита: до выезда, в пути, ждёт окна, на объекте; после всех визитов done."""
    for visit in visits:
        stages: tuple[tuple[EngineerStatus, int], ...] = (
            ("idle", visit.depart),
            ("moving", visit.arrive),
            ("waiting", visit.start),
            ("onsite", visit.finish),
        )
        for status, until in stages:
            if at_s < until * 60:
                return status, visit.order_id, until
    return ("done", None, None) if visits else ("idle", None, None)
