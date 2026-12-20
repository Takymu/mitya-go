"""Расчёт дня (Б5a): события, состояние дня, хуки шагов, стратегия и попытки, движок, запись, выбор и варианты плана."""

from __future__ import annotations

import math
import threading
import time
import uuid
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from types import MappingProxyType
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from planner.kernel import KERNEL
from planner.kernel.api import Attempt, Cancel, Moment, Outcome, Progress
from planner.kernel.changes import Actor, Block, Change, Conflict, Entry, Put
from planner.kernel.evaluation import Evaluation
from planner.kernel.messages import Message, message
from planner.kernel.records import (
    ENGINEER_DELAYED,
    ENGINEER_UNAVAILABLE,
    EVENT_DATA,
    ORDER_ADDED,
    ORDER_CANCELLED,
    ORDER_POSTPONED,
    RECORD_KINDS,
    Day,
    DayState,
    EngineerState,
    Event,
    Order,
    Plan,
    PositionFact,
    Route,
    StatusFact,
)
from planner.kernel.runtime import assembly, loader, store, validator
from planner.kernel.runtime.assembly import Assembled
from planner.kernel.runtime.store import Records
from planner.kernel.runtime.view import Runtime, RuntimeView, open_view, render, replanning
from planner.kernel.settings import GUARDING, KernelSettings, Layer, VariantParams, merge_layers
from planner.kernel.vocabulary import Instance, Solution, solution_problem

HookChanges = tuple[tuple[str, tuple[Change, ...]], ...]
Report = Callable[[float, Message | None], None]
OVERFLOW = f"{KERNEL}.tier.overflow"
LIMITED = f"{KERNEL}.search.limited"
LIMIT_MARGIN_S = 0.5
PREVIEW_INTERVAL_S = 1
SELECTED = "selected"
KERNEL_ACTOR = Actor(kind="kernel", id=KERNEL)
RUN_KINDS = (Day, Plan, Event, PositionFact, StatusFact)
EVENT_STEPS = ("kernel.select", "before:event", "after:event")
CLOCK_FIELD = "clock_s"
CLOCK_STARTED = "clock_started_at"
QUEUE = threading.RLock()
FLEET = "fleet-size"
FLEET_COUNT = "engineers"
MOSCOW = ZoneInfo("Europe/Moscow")
NAME_LANG = "ru"
DRIFT_ORIGIN = "drift"


@dataclass(frozen=True)
class PlanRequest:
    """Запрос расчёта: день, кто, параметры варианта, события, план-основа, группа вариантов, origin и секунда."""

    day_id: str
    actor: Actor
    params: VariantParams
    events: tuple[Event, ...] = ()
    base_id: str | None = None
    group_id: str | None = None
    origin: str = "engine"
    at_s: int | None = None
    notes: tuple[Message, ...] = ()
    name: str = ""


@dataclass(frozen=True)
class Solved:
    """Ответ движка, прошедший validator.admit: сборка под движок, решение, id движка и заметки переходов."""

    assembled: Assembled
    solution: Solution
    engine_id: str
    notes: tuple[Message, ...] = ()


def state_at(
    runtime: Runtime,
    day_id: str,
    at_s: int,
    changes: Sequence[Change] = (),
    plan_id: str | None = None,
    basis: int | None = None,
) -> DayState:
    """store.day_state на записи журнала basis (None последняя) со слоями plan_id и changes, затем apply_events."""
    records = runtime.store.records(day_id, plan_id, basis, changes)
    basis = _head(runtime, day_id) if basis is None else basis
    selected = _selected(records)
    planned = {} if selected is None else schedule(runtime, records, selected).routes
    return _state(records, planned, at_s, basis)


def _head(runtime: Runtime, day_id: str) -> int:
    last = getattr(runtime.store, "last_seq", None)
    return last(day_id) if last is not None else max((entry.seq for entry in runtime.store.journal(day_id)), default=0)


def _selected(records: Records) -> Plan | None:
    return next((item for item in records.all(Plan) if item.status == SELECTED), None)


def schedule(runtime: Runtime, records: Records, plan: Plan) -> Evaluation:
    """Плановое расписание версии плана из кэша, иначе под QUEUE оценка в состоянии дня её расчёта и запись в кэш."""
    cached = runtime.store.cached(plan.id, plan.version)
    if cached is not None:
        return cached
    with QUEUE, runtime.store.transaction():
        cached = runtime.store.cached(plan.id, plan.version)
        if cached is not None:
            return cached
        evaluation = _scheduled(runtime, plan)
        runtime.store.cache(plan.id, plan.version, evaluation)
        return evaluation


def _scheduled(runtime: Runtime, plan: Plan, params: VariantParams | None = None) -> Evaluation:
    """Оценка как при записи плана, по params или по своим параметрам: записи со слоями на basis, события расчёта."""
    changes = plan_changes(runtime, plan, plan.basis)
    records = runtime.store.records(plan.day_id, plan.id, plan.basis, changes)
    selected = _selected(records)
    planned = {} if selected is None or selected.id == plan.id else schedule(runtime, records, selected).routes
    state = _state(records, planned, plan.planned_from * 60, plan.basis)
    events = tuple(found for found in (records.get(Event, event_id) for event_id in plan.events) if found)
    view = open_view(runtime, KERNEL_ACTOR, state, params or plan.params, plan)
    return replace(view, events=events, changes=changes).evaluate(plan.routes)


def plan_changes(runtime: Runtime, plan: Plan, basis: int) -> tuple[Change, ...]:
    """Слои предков и плана на basis, включая перенесённые выбором в день."""
    lineage = _lineage(runtime.store.records(plan.day_id), plan)
    restored = {
        plan_id: layer
        for entry in runtime.store.journal(plan.day_id) if entry.seq > basis
        for plan_id, layer in entry.layers.items() if plan_id in lineage
    }
    changes = tuple(change for plan_id in lineage for change in restored.get(plan_id, ()))
    return changes + tuple(change for plan_id in lineage for change in runtime.store.layer(plan_id))


def redrawn(view: RuntimeView, records: Records) -> DayState:
    """Состояние дня вида в его секунду по записям records и расписанию выбранного в виде плана из кэша."""
    selected = _selected(view.records)
    cached = view.store.cached(selected.id, selected.version) if selected else None
    return _state(records, cached.routes if cached else {}, view.day.at_s, view.day.basis)


def _state(records: Records, planned: Mapping[str, Route], at_s: int, basis: int) -> DayState:
    return apply_events(store.day_state(records, planned, at_s, basis), tuple(records.all(Event)))


def apply_events(state: DayState, events: Sequence[Event]) -> DayState:
    """Пять видов базы до state.at: pool без заявок из done, unavailable закрывает, delayed сдвигает free_at."""
    arrivals = {event.data.get("order_id") for event in events if event.kind == ORDER_ADDED}
    pool = dict.fromkeys(order_id for order_id in state.pool if order_id not in arrivals)
    engineers = dict(state.engineers)
    frozen = {visit.order_id for engineer in engineers.values() for visit in engineer.done}
    for event in sorted(events, key=lambda item: item.at):
        if event.at > state.at or event.kind not in EVENT_DATA:
            continue
        data = EVENT_DATA[event.kind].model_validate(event.data)
        if event.kind == ORDER_ADDED and data.order_id not in frozen:
            pool[data.order_id] = None
        elif event.kind == ORDER_CANCELLED or (event.kind == ORDER_POSTPONED and data.until > state.at):
            pool.pop(data.order_id, None)
        elif event.kind in (ENGINEER_UNAVAILABLE, ENGINEER_DELAYED):
            engineers[data.engineer_id] = _available(engineers.get(data.engineer_id), event, data, state.at)
    return replace(state, pool=tuple(pool), engineers=MappingProxyType(engineers))


def _available(current: EngineerState | None, event: Event, data: Any, at: int) -> EngineerState:
    engineer = current or EngineerState(engineer_id=data.engineer_id, free_at=at)
    if event.kind == ENGINEER_UNAVAILABLE:
        return replace(engineer, closed=True)
    return replace(engineer, free_at=max(engineer.free_at, event.at + data.minutes))


def take_events(view: RuntimeView, events: Sequence[Event]) -> tuple[Entry, tuple[Change, ...]] | Block:
    """Шаг event: before:event, Put событий одной записью, after:event; хуки черновые; id дня с другим телом: taken."""
    taken = _take_events((view,), events)
    return taken if isinstance(taken, Block) else (taken[0], taken[1][0])


def _take_events(
    views: Sequence[RuntimeView], events: Sequence[Event]
) -> tuple[Entry, tuple[tuple[Change, ...], ...]] | Block:
    """take_events для вариантов: before:event набора каждого вида до записи, события один раз, after:event каждого."""
    first = views[0]
    records = first.store.records(first.day.day_id)
    rewritten = next((item for item in events if records.get(Event, item.id) not in (None, item)), None)
    if rewritten is not None:
        return Block(message(KERNEL, "event.taken", event=rewritten.id))
    befores: list[HookChanges] = []
    for view in views:
        before = _before_events(view, events)
        if isinstance(before, Block):
            return before
        befores.append(before)
    entry = first.store.apply(first.day.day_id, first.actor, "kernel.event", [Put(item) for item in events], first.now)
    return entry, tuple(_after_events(view, entry, before, events) for view, before in zip(views, befores, strict=True))


def _after_events(view: RuntimeView, entry: Entry, before: HookChanges, events: Sequence[Event]) -> tuple[Change, ...]:
    drafted = _flat(before)
    later = replace(view, day=replace(view.day, basis=entry.seq), changes=(*view.changes, *drafted))
    after = (run_hooks(later, "after:event", Moment("after:event", event=item)) for item in events)
    return (*drafted, *(change for answer in after for change in _flat(answer)))


def _stage_events(views: Sequence[RuntimeView], events: Sequence[Event]) -> tuple[tuple[Change, ...], ...] | Block:
    """События и результаты хуков каждого варианта остаются в черновике до записи всей группы."""
    records = views[0].store.records(views[0].day.day_id)
    rewritten = next((item for item in events if records.get(Event, item.id) not in (None, item)), None)
    if rewritten is not None:
        return Block(message(KERNEL, "event.taken", event=rewritten.id))
    drafts = []
    for view in views:
        before = _before_events(view, events)
        if isinstance(before, Block):
            return before
        drafted = (*(Put(item) for item in events), *_flat(before))
        sandbox = replace(view, changes=(*view.changes, *drafted))
        after = tuple(
            answer for item in events for answer in run_hooks(sandbox, "after:event", Moment("after:event", event=item))
        )
        drafts.append((*drafted, *_flat(after)))
    return tuple(drafts)


def _before_events(view: RuntimeView, events: Sequence[Event]) -> Block | HookChanges:
    answers: HookChanges = ()
    for item in events:
        problem = _event_problem(item)
        if problem is not None:
            return Block(problem)
        answer = run_hooks(view, "before:event", Moment("before:event", event=item))
        if isinstance(answer, Block):
            return answer
        answers += answer
    return answers


def _event_problem(event: Event) -> Message | None:
    model = EVENT_DATA.get(event.kind)
    if model is None:
        return None
    try:
        model.model_validate(event.data)
    except ValidationError:
        return message(KERNEL, "event.data", kind=event.kind, event=event.id)
    return None


def _journal(view: RuntimeView, action: str, answers: HookChanges, cause: int) -> None:
    for plugin_id, changes in answers:
        view.store.apply(view.day.day_id, Actor("plugin", plugin_id), action, changes, view.now, cause=cause)


def pull_facts(view: RuntimeView, since_s: int, until_s: int) -> Entry | None:
    """Часы дня: field-sources по порядку конфига за [since_s, until_s), годные факты записью от kernel; нет: None."""
    answers = loader.collect(
        view.registry, "field-sources", view.scoped, lambda source, scoped: source(since_s, until_s, scoped)
    )
    facts = tuple(Put(fact) for _, found in answers for fact in found if _in_window(fact, since_s, until_s))
    if not facts:
        return None
    return view.store.apply(view.day.day_id, KERNEL_ACTOR, "kernel.facts", facts, view.now)


def _in_window(fact: Any, since_s: int, until_s: int) -> bool:
    """Факт с поля в окне [since_s, until_s), у точки широта и долгота в пределах земли."""
    if not isinstance(fact, (PositionFact, StatusFact)) or not since_s <= fact.at_s < until_s:
        return False
    return not isinstance(fact, PositionFact) or (abs(fact.point.lat) <= 90 and abs(fact.point.lon) <= 180)


def run_hooks(view: RuntimeView, hook: str, moment: Moment) -> Block | tuple[tuple[str, tuple[Change, ...]], ...]:
    """Хуки по порядку конфига: before отдаёт первый Block или отказ foreign_changes; в after это RuntimeError."""
    answers: list[tuple[str, tuple[Change, ...]]] = []
    for handler in view.registry.hooks.get(hook, ()):
        answer = handler.value(moment, view.scoped(handler.plugin_id))
        problem = _hook_problem(view, handler.plugin_id, hook, answer)
        if problem is not None and hook.startswith("before:"):
            return answer if isinstance(answer, Block) else Block(problem)
        if problem is not None:
            raise RuntimeError(problem)
        if answer:
            answers.append((handler.plugin_id, tuple(answer)))
    return tuple(answers)


def _hook_problem(
    view: RuntimeView, plugin_id: str, hook: str, answer: Block | Sequence[Change] | None
) -> Message | None:
    if isinstance(answer, Block):
        return message(KERNEL, "hook.after-block", plugin=plugin_id, hook=hook)
    problems = loader.foreign_changes(view.registry, plugin_id, tuple(answer or ()), view.records)
    return problems[0] if problems else None


def solve(view: RuntimeView, progress: Progress | None = None, preview: Callable[[Solved], None] | None = None) -> Solved | Block:
    """По engine_order: assemble, solve, admit; заметки engine.unavailable, fallback, failed; Block engine.features, none."""
    order = assembly.engine_order(view.registry, view.kernel)
    if not order:
        return Block(_unfit(view.registry))
    notes = _fallback_notes(view.registry, view.kernel, order)
    reasons: list[Message] = []
    for index, engine_id in enumerate(order):
        if view.cancel.is_set():
            return Block(message(KERNEL, "cancelled"))
        answer = _run_engine(view, engine_id, progress, preview)
        if isinstance(answer, Solved):
            return replace(answer, notes=(*notes, *answer.notes))
        if isinstance(answer, Block):
            return answer
        reasons.append(answer)
        notes += (answer,)
        if index + 1 < len(order):
            notes += (message(KERNEL, "engine.fallback", engine=engine_id, next=order[index + 1]),)
    if reasons and all(reason.key == OVERFLOW for reason in reasons):
        return Block(reasons[0])
    return Block(message(KERNEL, "engine.none"))


def _fallback_notes(registry: loader.Registry, kernel: KernelSettings, order: tuple[str, ...]) -> tuple[Message, ...]:
    """Заметка engine.unavailable, когда выбранный движок выключен или не в order: расчёт идёт на первом в order."""
    if kernel.engine not in registry.statuses or kernel.engine in order or not order:
        return ()
    return (message(KERNEL, "engine.unavailable", engine=kernel.engine, next=order[0]),)


def _unfit(registry: loader.Registry) -> Message:
    """Почему ни один движок не взят: первый обязательный пункт плагина, которого нет у движка, иначе engine.none."""
    reasons = (reason for id in assembly.engines(registry) for reason in assembly.incompatible(registry, id).values())
    return next(reasons, message(KERNEL, "engine.none"))


def _run_engine(view: RuntimeView, engine_id: str, progress: Progress | None, preview: Callable[[Solved], None] | None = None) -> Solved | Block | Message:
    engine_view = replace(view, supports=view.registry.supports.get(engine_id))
    assembled = assembly.assemble(view.registry, engine_view, engine_view.scoped, engine_id)
    if isinstance(assembled, Message):
        return assembled
    instance = assembled.instance
    gate = run_hooks(engine_view, "before:solve", Moment("before:solve", plan=view.plan, instance=instance))
    if isinstance(gate, Block):
        return gate

    def report(solution: Solution) -> None:
        if progress is not None:
            progress(solution)
        if preview is not None and not isinstance(validator.admit(solution, instance), Message):
            preview(Solved(assembled, solution, engine_id, assembled.notes))

    try:
        engine = next(item.value for item in view.registry.points.get("engine", ()) if item.plugin_id == engine_id)
        solution = engine.solve(instance, _checked(report, instance), engine_view.scoped(engine_id))
    except Exception as error:
        return _failure(error, engine_id)
    routes = validator.admit(solution, instance)
    if isinstance(routes, Message):
        return routes
    evaluation = view.evaluate(_with_done(view.day, routes))
    if evaluation.violations:
        return evaluation.violations[0].message
    return Solved(assembled, solution, engine_id, assembled.notes)


def _checked(progress: Progress | None, instance: Instance) -> Progress:
    def report(solution: Solution) -> None:
        if progress is not None and solution_problem(solution, instance) is None:
            progress(solution)

    return report


def _failure(error: Exception, engine_id: str) -> Message:
    reason = error.args[0] if error.args else None
    return reason if isinstance(reason, Message) else message(KERNEL, "engine.failed", engine=engine_id)


def make_attempt(view: RuntimeView, deadline: float, preview: Callable[[Outcome], None] | None = None) -> Attempt:
    """Attempt: changes на копии, initial, бюджет до deadline, хуки before:*, после отмены Block(kernel.cancelled)."""
    last_preview = float("-inf")

    def attempt(
        changes: Sequence[Change] = (),
        initial: Mapping[str, Sequence[str]] | None = None,
        time_limit_s: int | None = None,
    ) -> Outcome | Block:
        remaining = math.ceil(deadline - time.monotonic())
        if view.cancel.is_set():
            return Block(message(KERNEL, "cancelled"))
        if remaining <= 0:
            return Block(message(KERNEL, "budget.spent"))
        trial = _trial(view, tuple(changes), initial, min(time_limit_s or remaining, remaining))
        gate = run_hooks(trial, "before:assemble", Moment("before:assemble", plan=view.plan))

        def show(solved: Solved) -> None:
            nonlocal last_preview
            now = time.monotonic()
            if now - last_preview < PREVIEW_INTERVAL_S:
                return
            last_preview = now
            routes = _with_done(view.day, solved.solution.routes)
            evaluation = trial.evaluate(routes)
            if preview is not None and not evaluation.violations:
                preview(Outcome(plan=_draft(view, solved, routes), instance=solved.assembled.instance, solution=solved.solution, evaluation=evaluation, changes=tuple(changes)))

        solved = gate if isinstance(gate, Block) else solve(trial, preview=show if preview is not None else None)
        if isinstance(solved, Block):
            return solved
        if view.cancel.is_set():
            return Block(message(KERNEL, "cancelled"))
        moment = Moment("before:validate", plan=view.plan, instance=solved.assembled.instance, solution=solved.solution)
        gate = run_hooks(trial, "before:validate", moment)
        if isinstance(gate, Block):
            return gate
        routes = _with_done(view.day, solved.solution.routes)
        return Outcome(
            plan=_draft(view, solved, routes),
            instance=solved.assembled.instance,
            solution=solved.solution,
            evaluation=trial.evaluate(routes),
            changes=tuple(changes),
        )

    return attempt


def _trial(
    view: RuntimeView, changes: tuple[Change, ...], initial: Mapping[str, Sequence[str]] | None, limit: int
) -> RuntimeView:
    trial = replace(view, kernel=view.kernel.model_copy(update={"time_limit_s": limit}), changes=view.changes + changes)
    if initial is None:
        return trial
    base = view.plan or Plan(id="", day_id=view.day.day_id, version=0, routes={}, params=view.params)
    seeded = replace(base, routes={key: tuple(orders) for key, orders in initial.items()})
    return replace(trial, plan=seeded, kernel=trial.kernel.model_copy(update={"from_scratch": False}))


def _with_done(state: DayState, routes: Mapping[str, Sequence[str]]) -> dict[str, tuple[str, ...]]:
    """Маршруты ответа движка с замороженными визитами дня впереди: движок их не видит, план их хранит."""
    done = {engineer_id: tuple(visit.order_id for visit in item.done) for engineer_id, item in state.engineers.items()}
    engineers = dict.fromkeys([*(engineer_id for engineer_id, orders in done.items() if orders), *routes])
    return {engineer_id: (*done.get(engineer_id, ()), *routes.get(engineer_id, ())) for engineer_id in engineers}


def _draft(view: RuntimeView, solved: Solved, routes: Mapping[str, tuple[str, ...]]) -> Plan:
    status = view.registry.statuses.get(solved.engine_id)
    return Plan(
        id="",
        day_id=view.day.day_id,
        version=1,
        routes=dict(routes),
        params=view.params,
        planned_from=view.day.at,
        basis=view.day.basis,
        parent_id=view.plan.id if view.plan else None,
        notes=solved.notes,
        tiers=view.kernel.tiers,
        engine=f"{solved.engine_id}@{status.manifest.version}" if status else solved.engine_id,
        instance_id=solved.assembled.instance.id,
        seed=solved.assembled.instance.search.seed,
        time_limit_s=solved.assembled.instance.search.time_limit_s,
    )


def run_strategy(view: RuntimeView, attempt: Attempt) -> Outcome | Block:
    """Точка strategy: первый ответ не None по порядку конфига; без стратегий одна попытка со всем бюджетом."""
    order = assembly.engine_order(view.registry, view.kernel)
    if order:
        view = replace(view, supports=view.registry.supports.get(order[0]))
    answer = loader.first(view.registry, "strategy", view.scoped, lambda strategy, scoped: strategy(attempt, scoped))
    return attempt() if answer is None else answer


def compute(
    runtime: Runtime,
    request: PlanRequest,
    cancel: Cancel | None = None,
    report: Report | None = None,
    taken: Callable[[Entry], None] | None = None,
) -> Outcome | Block:
    """Расчёт с событиями и хуками в Outcome.changes без записи в день; ход плагинов в report."""
    prepared = _prepared(runtime, (request,), taken)
    if isinstance(prepared, Block):
        return prepared
    base, (drafted,), basis = prepared
    return _calculate(runtime, request, base, drafted, basis, cancel, report)


def ensure_baseline(runtime: Runtime, day_id: str) -> Plan | Block | Conflict | None:
    """Один сохранённый базовый черновик дня, построенный первой допустимой вставкой через общий валидатор."""
    with QUEUE, runtime.store.transaction():
        records = runtime.store.records(day_id)
        existing = next((plan for plan in records.all(Plan) if plan.engine.startswith("engine-baseline@")), None)
        if existing is not None:
            return existing
        params = params_for(runtime, ())
        if isinstance(params, Block):
            return params
        registry = runtime.registry(params.plugins)
        engine = registry.named("engine", "engine-baseline")
        if engine is None:
            return None
        settings = {**params.settings.get(KERNEL, {}), "engine": "engine-baseline", "from_scratch": True, "time_limit_s": 600}
        params = params.model_copy(update={"settings": {**params.settings, KERNEL: settings}})
        view = open_view(runtime, KERNEL_ACTOR, state_at(runtime, day_id, 0), params)
        assembled = assembly.assemble(view.registry, view, view.scoped)
        if isinstance(assembled, Message):
            return Block(assembled)
        solution = engine.value.solve(assembled.instance, lambda solution: None, view.scoped("engine-baseline"))
        routes = validator.admit(solution, assembled.instance)
        if isinstance(routes, Message):
            return Block(routes)
        solved = Solved(assembled, solution, "engine-baseline", assembled.notes)
        outcome = Outcome(
            plan=_draft(view, solved, routes),
            instance=assembled.instance,
            solution=solution,
            evaluation=view.evaluate(routes),
        )
        name = plan_text(runtime, params, message("engine-baseline", "name"))
        request = PlanRequest(day_id=day_id, actor=KERNEL_ACTOR, params=params, origin="baseline", name=name)
        return commit(runtime, request, outcome)


def _base(runtime: Runtime, request: PlanRequest) -> Plan | Block | None:
    if request.base_id is None:
        return None
    found = runtime.store.records(request.day_id).get(Plan, request.base_id)
    return found or Block(message(KERNEL, "plan.missing", plan=request.base_id))


def _at_s(request: PlanRequest) -> int:
    if request.at_s is not None:
        return request.at_s
    return 60 * min((item.at for item in request.events), default=0)


def _prepared(
    runtime: Runtime, requests: Sequence[PlanRequest], taken: Callable[[Entry], None] | None = None
) -> tuple[Plan | None, tuple[tuple[Change, ...], ...], int] | Block:
    """План-основа, частные события и черновики хуков каждого варианта на текущем basis."""
    request = requests[0]
    base = _base(runtime, request)
    if isinstance(base, Block):
        return base
    if not request.events:
        return base, ((),) * len(requests), _head(runtime, request.day_id)
    with QUEUE, runtime.store.transaction():
        state = state_at(runtime, request.day_id, _at_s(request), plan_id=request.base_id)
        views = tuple(_drafting(runtime, item, state, base) for item in requests)
        answer = _stage_events(views, request.events)
        if isinstance(answer, Block):
            return answer
        return base, answer, state.basis


def _drafting(runtime: Runtime, request: PlanRequest, state: DayState, base: Plan | None) -> RuntimeView:
    """Вид расчёта нового плана: записи со слоями основы, view.plan это основа или None при расчёте с нуля."""
    view = open_view(runtime, request.actor, state, request.params, base)
    return replace(
        view, plan=None if view.kernel.from_scratch else base, layer_id=base.id if base else None, drafting=True
    )


def _calculate(
    runtime: Runtime,
    request: PlanRequest,
    base: Plan | None,
    drafted: tuple[Change, ...],
    basis: int,
    cancel: Cancel | None,
    report: Report | None = None,
    preview: Callable[[Outcome], None] | None = None,
) -> Outcome | Block:
    if cancel is not None and cancel.is_set():
        return Block(message(KERNEL, "cancelled"))
    notes: list[Message] = []
    state = state_at(runtime, request.day_id, _at_s(request), drafted, request.base_id, basis)
    view = replace(
        _drafting(runtime, request, state, base),
        changes=drafted,
        events=request.events,
        replanning=replanning(request.events, state),
        on_note=notes.append,
        on_report=report,
    )
    view = view if cancel is None else replace(view, cancel=cancel)
    deadline = time.monotonic() + view.kernel.time_limit_s
    show = None if preview is None else lambda outcome: preview(replace(outcome, changes=(*drafted, *outcome.changes)))
    outcome = run_strategy(view, make_attempt(view, deadline, show))
    if isinstance(outcome, Block):
        return outcome
    if time.monotonic() >= deadline - LIMIT_MARGIN_S:
        notes.append(message(KERNEL, "search.limited", seconds=view.kernel.time_limit_s))
    noted = (*_disabled(view.registry), *outcome.plan.notes, *notes)
    unique = tuple(note for index, note in enumerate(noted) if note not in noted[:index])
    return replace(outcome, plan=replace(outcome.plan, notes=unique), changes=(*drafted, *outcome.changes))


def _disabled(registry: loader.Registry) -> tuple[Message, ...]:
    """Решение 26: причины выключенных плагинов набора варианта идут в Plan.notes, план строится без них."""
    statuses = (registry.statuses[id] for id in registry.plugins if id in registry.statuses)
    return tuple(reason for status in statuses if not status.enabled for reason in status.reasons)


def commit(runtime: Runtime, request: PlanRequest, outcome: Outcome) -> Plan | Block | Conflict:
    """Шаг commit под QUEUE: stale, before:commit, новый план, слой, расписание и запись на диск."""
    with QUEUE, runtime.store.transaction():
        return _commit(runtime, request, outcome)


def _commit(runtime: Runtime, request: PlanRequest, outcome: Outcome) -> Plan | Block | Conflict:
    if not isinstance(outcome, Outcome):
        return outcome
    built = _built(runtime, request, outcome)
    admitted = _admitted(runtime, request, built)
    if isinstance(admitted, (Block, Conflict)):
        return admitted
    built, = _publish_events(runtime, request, (built,))
    plan = _written(runtime, request, built, *admitted)
    runtime.store.save()
    notify_committed(runtime, (plan,))
    return plan


def _built(runtime: Runtime, request: PlanRequest, outcome: Outcome) -> Outcome:
    """Расчёт с планом в том виде, в каком он будет записан, до хуков before:commit; уже выбранный id сохраняется."""
    draft = outcome.plan
    plan_id = draft.id or uuid.uuid4().hex
    plan = replace(
        draft,
        id=plan_id,
        day_id=request.day_id,
        name=request.name or draft.name or plan_name(runtime, request),
        params=request.params,
        parent_id=request.base_id,
        group_id=request.group_id or plan_id,
        origin=request.origin,
        events=tuple(item.id for item in request.events),
        notes=(*draft.notes, *(note for note in request.notes if note not in draft.notes)),
    )
    return replace(outcome, plan=plan)


def plan_name(runtime: Runtime, request: PlanRequest) -> str:
    """Название нового плана по времени создания в Москве: обычный расчёт или автоматический пересчёт."""
    at = creation_minute(runtime)
    if request.origin == DRIFT_ORIGIN:
        return plan_text(runtime, request.params, message(KERNEL, "plan.name-drift", at=at))
    return plan_text(runtime, request.params, message(KERNEL, "plan.name", at=at))


def plan_text(runtime: Runtime, params: VariantParams, note: Message) -> str:
    """Перевод названия плана на русский по словарю ядра; нет ключа: сам ключ."""
    namespace, _, key = note.key.partition(".")
    template = loader.dictionaries(runtime.registry(params.plugins), NAME_LANG).get(namespace, {}).get(key)
    return render(template, note.params, NAME_LANG) if template is not None else note.key


def creation_minute(runtime: Runtime) -> int:
    """Минуты от полуночи момента runtime.clock в Москве."""
    now = datetime.fromisoformat(runtime.clock()).astimezone(MOSCOW)
    return now.hour * 60 + now.minute


def _admitted(
    runtime: Runtime, request: PlanRequest, outcome: Outcome
) -> tuple[RuntimeView, HookChanges] | Block | Conflict:
    draft = outcome.plan
    records = runtime.store.records(request.day_id)
    rewritten = next((item for item in request.events if records.get(Event, item.id) not in (None, item)), None)
    if rewritten is not None:
        return Block(message(KERNEL, "event.taken", event=rewritten.id))
    clash = stale(runtime, request.day_id, draft.basis, request.base_id or "", events=request.events)
    if clash is not None:
        return clash
    if outcome.evaluation.violations:
        return Block(outcome.evaluation.violations[0].message)
    state = state_at(runtime, request.day_id, draft.planned_from * 60, outcome.changes, request.base_id, draft.basis)
    view = replace(
        open_view(runtime, request.actor, state, request.params, draft),
        changes=outcome.changes,
        layer_id=request.base_id,
    )
    moment = Moment(
        "before:commit", plan=draft, instance=outcome.instance, solution=outcome.solution, evaluation=outcome.evaluation
    )
    gate = run_hooks(view, "before:commit", moment)
    return gate if isinstance(gate, Block) else (view, gate)


def _publish_events(runtime: Runtime, request: PlanRequest, outcomes: Sequence[Outcome]) -> tuple[Outcome, ...]:
    """События группы записываются один раз; исходный basis и частные входы вариантов сохраняются."""
    if not request.events:
        return tuple(outcomes)
    runtime.store.apply(
        request.day_id, request.actor, "kernel.event", tuple(map(Put, request.events)), runtime.clock()
    )
    return tuple(outcomes)


def _written(runtime: Runtime, request: PlanRequest, outcome: Outcome, view: RuntimeView, gate: HookChanges) -> Plan:
    plan = outcome.plan
    plan_id = plan.id
    runtime.store.apply(request.day_id, request.actor, "kernel.commit", (Put(plan),), view.now)
    runtime.store.set_layer(plan_id, (*outcome.changes, *_flat(gate)))
    runtime.store.cache(plan_id, plan.version, outcome.evaluation)
    return plan


def notify_committed(runtime: Runtime, plans: Sequence[Plan]) -> None:
    """Уведомления о планах после сохранения всей группы и ответа операции, если он есть."""
    if runtime.on_plan_commit is not None:
        for plan in plans:
            runtime.on_plan_commit(runtime, plan)


def select(runtime: Runtime, actor: Actor, plan_id: str) -> Entry | Block | Conflict:
    """Шаг select под QUEUE: stale, before:select, статус selected, слой плана в день одной записью; plan.missing."""
    with QUEUE, runtime.store.transaction():
        return _select(runtime, actor, plan_id)


def _select(runtime: Runtime, actor: Actor, plan_id: str) -> Entry | Block | Conflict:
    plan = _find(runtime, plan_id)
    if plan is None:
        return Block(message(KERNEL, "plan.missing", plan=plan_id))
    clash = selection_conflict(runtime, plan)
    if clash is not None:
        return clash
    records = runtime.store.records(plan.day_id)
    evaluation = schedule(runtime, records, plan)
    if evaluation.violations:
        return Block(evaluation.violations[0].message)
    view = open_view(runtime, actor, state_at(runtime, plan.day_id, plan.planned_from * 60), plan.params, plan)
    gate = run_hooks(view, "before:select", Moment("before:select", plan=plan))
    if isinstance(gate, Block):
        return gate
    originals = {item: runtime.store.layer(item) for item in _lineage(records, plan)}
    layers = tuple(change for layer in originals.values() for change in layer)
    previous = _selected(records)
    released = () if previous is None or previous.id == plan_id else (Put(replace(previous, status="draft")),)
    changes = (*layers, *released, Put(replace(plan, status=SELECTED)))
    entry = runtime.store.apply(plan.day_id, actor, "kernel.select", changes, view.now, layers=originals)
    _journal(view, "before:select", gate, entry.seq)
    for item in _lineage(records, plan):
        runtime.store.set_layer(item, ())
    runtime.store.save()
    return entry


def selection_conflict(runtime: Runtime, plan: Plan) -> Conflict | None:
    """Тот же отказ по основе для дерева планов и команды выбора."""
    return None if plan.status == SELECTED else stale(runtime, plan.day_id, plan.basis, plan.id, selecting=True)


def stale(
    runtime: Runtime, day_id: str, basis: int, plan_id: str, selecting: bool = False,
    events: Sequence[Event] = (),
) -> Conflict | None:
    """kernel.basis.stale: после basis чужая запись меняла не только планы и точки (статус, событие, плагин)."""
    later = runtime.store.journal(day_id, basis)
    undone = {entry.reverts: entry.seq for entry in later if entry.action == "kernel.undo"}
    redone = {entry.reverts: entry.seq for entry in later if entry.action == "kernel.redo"}
    selected = {entry.seq for entry in later if entry.action == "kernel.select"}
    cancelled = {
        seq for entry in later
        if entry.action == "kernel.select" and entry.seq in undone and undone[entry.seq] not in redone
        for seq in (entry.seq, undone[entry.seq])
    }
    cancelled.update(
        seq for entry in later
        if entry.action == "kernel.undo" and entry.reverts in selected and entry.seq in redone
        for seq in (entry.seq, redone[entry.seq])
    )
    own = {entry.seq for entry in later if any(_puts_plan(change, plan_id) for change in entry.changes)}
    foreign = (
        entry for entry in later
        if entry.action != "kernel.save" and (own | cancelled).isdisjoint({entry.seq, entry.cause})
    )
    plan = runtime.store.records(day_id).get(Plan, plan_id) if plan_id else None
    if plan is not None and selecting:
        events = tuple(change.record for change in plan_changes(runtime, plan, basis)
                       if isinstance(change, Put) and isinstance(change.record, Event) and change.record.id in plan.events)
    events = (*events, *runtime.store.records(day_id, basis=basis).all(Event))
    changed = next((entry for entry in foreign if not _kept(runtime, day_id, plan, entry, selecting, events)), None)
    if changed is None:
        return None
    reason = message(KERNEL, "basis.stale", basis=basis, seq=changed.seq)
    return Conflict(plan_id=plan_id, expected=basis, actual=changed.seq, reason=reason)


def _kept(
    runtime: Runtime, day_id: str, plan: Plan | None, entry: Entry, selecting: bool, events: Sequence[Event],
) -> bool:
    """Обычная запись не старит основу; факты могут сохранить только выбираемый черновик дрейфа."""
    plugins = {plugin for change in entry.changes if isinstance(change, Put) and isinstance(change.record, Plan)
               for plugin in change.record.params.plugins}
    if plan is not None:
        plugins.update(plan.params.plugins)
    metadata = {kind.cls for kind in runtime.registry(tuple(sorted(plugins))).record_types() if not kind.planning_input}
    if all(_routine(change, metadata) or _title_only(change, entry) or (
        entry.action == "kernel.event" and isinstance(change, Put) and isinstance(change.record, Event)
        and change.record in events
    ) for change in entry.changes):
        return True
    if plan is None or not selecting:
        return False
    if entry.action == "kernel.select" and _same_layer(runtime, day_id, plan, entry, metadata, events):
        return True
    from planner.kernel.runtime import drift

    return plan.origin == drift.ORIGIN and drift.valid(runtime, day_id, plan)


def _same_layer(
    runtime: Runtime, day_id: str, plan: Plan, entry: Entry, metadata: Collection[type], events: Sequence[Event],
) -> bool:
    """Выбор другого варианта сохраняет основу при совпадающих изменениях черновика и известных событиях."""
    records = runtime.store.records(day_id)
    layer = {
        (type(change.record), change.record.id) if isinstance(change, Put) else (change.kind, change.id): change
        for item in _lineage(records, plan) for change in runtime.store.layer(item)
    }
    facts = {kind.cls for kind in runtime.registry(plan.params.plugins).record_types() if kind.plan_fact}
    for change in entry.changes:
        if _routine(change, metadata) or _title_only(change, entry):
            continue
        key = (type(change.record), change.record.id) if isinstance(change, Put) else (change.kind, change.id)
        if isinstance(change, Put) and isinstance(change.record, Event) and change.record in events:
            continue
        if key[0] in {Event, StatusFact, *facts} or layer.get(key) != change:
            return False
    return True


def _title_only(change: Change, entry: Entry) -> bool:
    if not isinstance(change, Put) or not isinstance(change.record, Day):
        return False
    previous = next((undo.record for undo in entry.undo if isinstance(undo, Put)
                     and isinstance(undo.record, Day) and undo.record.id == change.record.id), None)
    return previous is not None and replace(change.record, title=previous.title) == previous


def _routine(change: Change, metadata: Collection[type] = ()) -> bool:
    kind = type(change.record) if isinstance(change, Put) else change.kind
    return kind in metadata or (isinstance(change.record, (Plan, PositionFact)) if isinstance(change, Put) else kind is Plan)


def _puts_plan(change: Change, plan_id: str) -> bool:
    return isinstance(change, Put) and isinstance(change.record, Plan) and change.record.id == plan_id


def _find(runtime: Runtime, plan_id: str) -> Plan | None:
    for item in runtime.store.days():
        found = runtime.store.records(item.id).get(Plan, plan_id)
        if found is not None:
            return found
    return None


def _lineage(records: Records, plan: Plan) -> tuple[str, ...]:
    parent = records.get(Plan, plan.parent_id) if plan.parent_id else None
    return (*(_lineage(records, parent) if parent else ()), plan.id)


def restart(runtime: Runtime, actor: Actor, day_id: str) -> Day | Block:
    """Новый запуск: Day.id с run_of без часов симуляции, входы без планов, событий, фактов и заявок из событий."""
    with QUEUE, runtime.store.transaction():
        return _restart(runtime, actor, day_id)


def _restart(runtime: Runtime, actor: Actor, day_id: str) -> Day | Block:
    records = runtime.store.records(day_id)
    old = records.get(Day, day_id)
    if old is None:
        return Block(message(KERNEL, "day.missing", day=day_id))
    plugins = runtime.registry(merge_layers((runtime.deployer,)).plugins).record_types()
    own = (kind.cls for kind in plugins if kind.scope == "day")
    kinds = (*(cls for cls in RECORD_KINDS.values() if cls not in RUN_KINDS), *own)
    brought = _brought(runtime, day_id, records)
    inputs = (item for kind in kinds for item in records.all(kind) if not (kind is Order and item.id in brought))
    fields = {key: value for key, value in old.fields.items() if key not in (CLOCK_FIELD, CLOCK_STARTED)}
    run = replace(old, id=uuid.uuid4().hex, run_of=day_id, fields=fields)
    carried = _carried(records, run.id)
    changes = (Put(run), *map(Put, inputs), *((Put(carried),) if carried else ()))
    runtime.store.apply(run.id, KERNEL_ACTOR, "kernel.restart", changes, runtime.clock())
    baseline = ensure_baseline(runtime, run.id)
    if isinstance(baseline, (Block, Conflict)):
        return baseline if isinstance(baseline, Block) else Block(baseline.reason)
    runtime.store.save()
    return run


def _carried(records: Records, run_id: str) -> Plan | None:
    """Последний принятый план без событий из линии выбранного, выбранный в новом запуске; нет такого: None."""
    selected = _selected(records)
    if selected is None:
        return None
    lineage = (records.get(Plan, plan_id) for plan_id in reversed(_lineage(records, selected)))
    accepted = next((plan for plan in lineage if plan is not None and not plan.events), None)
    if accepted is None:
        return None
    return replace(accepted, id=uuid.uuid4().hex, day_id=run_id, version=1, basis=1, parent_id=None, group_id=None, status=SELECTED)


def _brought(runtime: Runtime, day_id: str, records: Records) -> set[str]:
    """Заявки из событий: по order-added и впервые пришедшие в день выбором плана или хуком события."""
    added = {item.data.get("order_id") for item in records.all(Event) if item.kind == ORDER_ADDED}
    first: dict[str, str] = {}
    for entry in runtime.store.journal(day_id):
        for change in entry.changes:
            if isinstance(change, Put) and isinstance(change.record, Order):
                first.setdefault(change.record.id, entry.action)
    return added | {order_id for order_id, action in first.items() if action in EVENT_STEPS}


def params_for(runtime: Runtime, layers: Sequence[Layer]) -> VariantParams | Block:
    """merge_layers слоёв default, deployer и layers с locked_keys, затем check_params; отказ первой причиной."""
    given = tuple(layer for layer in layers if layer.name not in GUARDING)
    registry = runtime.registry(merge_layers((runtime.deployer, *given)).plugins)
    plugins = {key: dict(value) for key, value in registry.settings.items()}
    kernel = KernelSettings().model_dump(mode="json") | plugins.get(KERNEL, {})
    defaults = Layer(name="default", settings=plugins | {KERNEL: kernel})
    layered = (defaults, runtime.deployer, *given)
    params = merge_layers(layered, loader.locked_keys(registry))
    problems = loader.check_params(registry, params)
    return Block(problems[0]) if problems else params


def variants(
    runtime: Runtime,
    request: PlanRequest,
    params: Sequence[VariantParams],
    report: Report | None = None,
    cancel: Cancel | None = None,
) -> tuple[Plan, ...] | Block | Conflict:
    """Варианты одного расчёта с общим group_id: variant_outcomes, затем commit_variants."""
    calculated = variant_outcomes(runtime, request, params, cancel, report)
    return calculated if isinstance(calculated, Block) else commit_variants(runtime, calculated)


def variant_outcomes(
    runtime: Runtime,
    request: PlanRequest,
    params: Sequence[VariantParams],
    cancel: Cancel | None = None,
    report: Report | None = None,
    taken: Callable[[Entry], None] | None = None,
    observe: Callable[[PlanRequest, Outcome | Block | None], bool | None] | None = None,
    names: Sequence[str] = (),
    cancel_for: Callable[[int], Cancel] | None = None,
    preview: Callable[[PlanRequest, Outcome], None] | None = None,
) -> tuple[tuple[PlanRequest, Outcome], ...] | Block:
    """check_params, события в черновике, расчёт каждого варианта; ход i-го из n в report: (i + f) / n."""
    problems = tuple(found for item in params for found in loader.check_params(runtime.registry(item.plugins), item))
    if problems:
        return Block(problems[0])
    group_id = request.group_id or (uuid.uuid4().hex if len(params) > 1 else None)
    requests = tuple(replace(request, params=item, group_id=group_id, name=names[index] if index < len(names) else request.name) for index, item in enumerate(params))
    prepared = _prepared(runtime, requests, taken)
    if isinstance(prepared, Block):
        return prepared
    base, drafts, basis = prepared
    calculated: list[tuple[PlanRequest, Outcome]] = []
    for index, (variant, drafted) in enumerate(zip(requests, drafts, strict=True)):
        if observe is not None:
            observe(variant, None)
        variant_report = report if observe is not None else share(report, index, len(requests))
        variant_cancel = cancel_for(index) if cancel_for is not None else cancel
        plan_id = uuid.uuid4().hex

        def built(outcome: Outcome) -> Outcome:
            return _built(runtime, variant, replace(outcome, plan=replace(outcome.plan, id=plan_id)))

        show = None if preview is None else lambda outcome: preview(variant, built(outcome))
        outcome = _calculate(runtime, variant, base, drafted, basis, variant_cancel, variant_report, show)
        if variant_cancel is not None and variant_cancel.is_set() and (cancel is None or not cancel.is_set()):
            if observe is not None:
                observe(variant, Block(message(KERNEL, "cancelled")))
            continue
        if isinstance(outcome, Block):
            if observe is not None:
                observe(variant, outcome)
            return outcome
        if observe is not None:
            outcome = built(outcome)
            if observe(variant, outcome) is False:
                continue
        calculated.append((variant, outcome))
    return tuple(calculated)


def share(report: Report | None, index: int, count: int) -> Report | None:
    """Доля хода index-го из count планов в общем ходе report."""
    if report is None:
        return None
    return lambda fraction, note=None: report((index + fraction) / count, note)


def commit_variants(
    runtime: Runtime, calculated: Sequence[tuple[PlanRequest, Outcome]], *, persist: bool = True,
) -> tuple[Plan, ...] | Block | Conflict:
    """commit вариантов под одной QUEUE: stale и before:commit всех до записи, при отказе любого не пишется ни один."""
    with QUEUE, runtime.store.transaction():
        admitted: list[tuple[PlanRequest, Outcome, tuple[RuntimeView, HookChanges]]] = []
        for request, outcome in calculated:
            built = _built(runtime, request, outcome)
            found = _admitted(runtime, request, built)
            if isinstance(found, (Block, Conflict)):
                return found
            admitted.append((request, built, found))
        if not admitted:
            return ()
        published = _publish_events(runtime, admitted[0][0], tuple(outcome for _, outcome, _ in admitted))
        plans = tuple(
            _written(runtime, request, outcome, *gate)
            for (request, _, gate), outcome in zip(admitted, published, strict=True)
        )
        if persist:
            runtime.store.save()
            notify_committed(runtime, plans)
        return plans


def recommended(runtime: Runtime, plans: Sequence[Plan]) -> Plan:
    """Рекомендуемый план группы: минимум цены валидатора по ярусам в строгой шкале параметров первого плана (Р11)."""
    scale = _strict(plans[0].params)
    return min(plans, key=lambda plan: _tiered_cost(runtime, plan, scale))


def _strict(params: VariantParams) -> VariantParams:
    """Шкала сравнения с ярусом инженеров: fleet-size без заданного числа инженеров и с ценой каждого выведенного."""
    fleet = params.settings.get(FLEET, {})
    if FLEET not in params.plugins or (fleet.get(FLEET_COUNT) is None and fleet.get("min_engineers", True)):
        return params
    strict = {key: value for key, value in fleet.items() if key != FLEET_COUNT} | {"min_engineers": True}
    return params.model_copy(update={"settings": {**params.settings, FLEET: strict}})


def _tiered_cost(runtime: Runtime, plan: Plan, scale: VariantParams) -> tuple[int, ...]:
    own = _prices(plan.params) == _prices(scale)
    evaluation = runtime.store.cached(plan.id, plan.version) if own else _scheduled(runtime, plan, scale)
    if evaluation is None:
        return (1,)
    return (0, *(evaluation.cost.get(tier, 0) for tier in plan.tiers))


def _prices(params: VariantParams) -> tuple[tuple[str, ...], dict[str, dict[str, Any]]]:
    return params.plugins, {namespace: values for namespace, values in params.settings.items() if namespace != KERNEL}


def replan(
    view: RuntimeView, events: Sequence[Event], changes: Sequence[Change] = (), time_limit_s: int | None = None
) -> Outcome | Block:
    """view.replan для П39: compute на копии дня с changes, состояние в минуту первого события, бюджет time_limit_s."""
    before = _before_events(view, events)
    if isinstance(before, Block):
        return before
    drafted = (*view.changes, *changes, *(Put(item) for item in events), *_flat(before))
    sandbox = replace(view, changes=drafted, events=tuple(events), replanning=True, drafting=True)
    after = tuple(
        answer for item in events for answer in run_hooks(sandbox, "after:event", Moment("after:event", event=item))
    )
    sandbox = replace(sandbox, changes=(*drafted, *_flat(after)))
    records = view.store.records(view.day.day_id, view.plan_layer, None, sandbox.changes)
    selected = _selected(records)
    cached = view.store.cached(selected.id, selected.version) if selected else None
    at = min((item.at for item in events), default=view.day.at)
    limit = time_limit_s or view.kernel.time_limit_s
    sandbox = replace(
        sandbox,
        day=_state(records, cached.routes if cached else {}, at * 60, view.day.basis),
        kernel=view.kernel.model_copy(update={"time_limit_s": limit}),
    )
    return run_strategy(sandbox, make_attempt(sandbox, time.monotonic() + limit))


def _flat(answers: HookChanges) -> tuple[Change, ...]:
    return tuple(change for _, changes in answers for change in changes)
