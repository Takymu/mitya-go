"""kernel.day: состояние дня в секунду T для Дня и курсора времени."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from planner.kernel import KERNEL
from planner.kernel.changes import Actor
from planner.kernel.messages import message
from planner.kernel.records import (
    ENGINEER_DELAYED,
    ENGINEER_UNAVAILABLE,
    EVENT_DATA,
    FINISHED,
    INTERRUPTED,
    ORDER_ADDED,
    Day,
    EngineerState,
    Event,
    Plan,
    Route,
    StatusFact,
    Visit,
)
from planner.kernel.runtime import day, drift, store
from planner.kernel.runtime.commands import Rejected, clock_s
from planner.kernel.runtime.view import Runtime
from planner.kernel.views import DayArgs, DayView, DriftView, EngineerNow, EngineerStatus, PlanRef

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
    actual = _actual(records, at_s)
    events = tuple(sorted((item for item in records.all(Event) if item.at * 60 <= at_s), key=lambda item: item.at))
    later = {item.data["order_id"] for item in records.all(Event) if item.kind == ORDER_ADDED and item.at * 60 > at_s}
    pending = drift.pending(runtime, args.day_id, selected.id) if selected else None
    reason = drift.reason(pending) if pending else None
    return DayView(
        day_id=args.day_id,
        at_s=at_s,
        clock_s=clock,
        basis=state.basis,
        plan=PlanRef(id=selected.id, version=selected.version) if selected else None,
        pool=tuple(order_id for order_id in state.pool if order_id not in later),
        engineers={
            engineer_id: _now(
                engineer,
                planned.get(engineer_id, Route(engineer_id)),
                actual.get(engineer_id, Route(engineer_id)),
                events,
                at_s,
            )
            for engineer_id, engineer in state.engineers.items()
        },
        actual=actual,
        events=events,
        drift=DriftView(plan=PlanRef(id=pending.id, version=pending.version), reason=reason)
        if pending and reason
        else None,
    )


def _now(engineer: EngineerState, route: Route, actual: Route, events: Sequence[Event], at_s: int) -> EngineerNow:
    """Занятие по фактам и оставшемуся плану; уход не прерывает уже начатую работу на объекте."""
    reached = {visit.order_id for visit in (*actual.visits, *engineer.done)}
    remaining = tuple(visit for visit in route.visits if visit.order_id not in reached)
    route = replace(route, visits=(*engineer.done, *remaining))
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


def _actual(records: store.Records, at_s: int) -> dict[str, Route]:
    """Фактические маршруты с finished у визитов: true только у попытки с фактом finished."""
    routes = store.actual_routes(records, at_s)
    flags = _finished(records, at_s)
    return {
        engineer_id: _with_finished(route, flags.get(engineer_id, ()))
        for engineer_id, route in routes.items()
    }


def _finished(records: store.Records, at_s: int) -> dict[str, tuple[bool, ...]]:
    """Попытки визитов по инженерам в порядке фактических маршрутов и признак finished у каждой."""
    grouped: dict[str, list[StatusFact]] = {}
    statuses = sorted((fact for fact in records.all(StatusFact) if fact.at_s <= at_s), key=lambda fact: fact.at_s)
    for fact in statuses:
        grouped.setdefault(fact.engineer_id, []).append(fact)
    return {engineer_id: tuple(_is_finished(attempt) for attempt in _attempts(facts)) for engineer_id, facts in grouped.items()}


def _attempts(statuses: list[StatusFact]) -> list[list[StatusFact]]:
    """Попытки визита по заявке: закрытая фактом finished или interrupted и открытая, по времени начала."""
    running: dict[str, list[StatusFact]] = {}
    closed: list[list[StatusFact]] = []
    for fact in statuses:
        running.setdefault(fact.order_id, []).append(fact)
        if fact.status in (FINISHED, INTERRUPTED):
            closed.append(running.pop(fact.order_id))
    return sorted(closed + list(running.values()), key=lambda attempt: attempt[0].at_s)


def _is_finished(attempt: list[StatusFact]) -> bool:
    """Попытка закрыта фактом finished, а не interrupted или открыта."""
    return attempt[-1].status == FINISHED


def _with_finished(route: Route, flags: Sequence[bool]) -> Route:
    """Маршрут с finished у визита по признаку одноимённой попытки."""
    visits = tuple(
        replace(visit, finished=index < len(flags) and flags[index]) for index, visit in enumerate(route.visits)
    )
    return replace(route, visits=visits)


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
