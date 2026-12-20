"""Команды (Б5b): исполнение по порядку контракта, отмена и повтор по лицу, длинные операции, лицо по токену, intake."""

from __future__ import annotations

import hashlib
import json
import logging
import math
import threading
import time
import uuid
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from functools import partial
from types import MappingProxyType
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field, ValidationError
from pydantic_core import to_jsonable_python

from planner.kernel import FROZEN, KERNEL
from planner.kernel.api import Export, Moment, Outcome, Query
from planner.kernel.changes import (
    REDO,
    UNDO,
    Actor,
    Block,
    Change,
    CommandCall,
    Committed,
    Conflict,
    Delete,
    Entry,
    Put,
    Reply,
    move_target,
    redo_target,
    undo_target,
)
from planner.kernel.editor import Notification, Operation
from planner.kernel.evaluation import Evaluation, Violation
from planner.kernel.messages import Message, message
from planner.kernel.records import EVENT_DATA, Day, DayState, Engineer, Event, Order, Plan, PositionFact, StatusFact
from planner.kernel.runtime import drift, saved
from planner.kernel.runtime.day import (
    CLOCK_FIELD,
    CLOCK_STARTED,
    FLEET,
    FLEET_COUNT,
    KERNEL_ACTOR,
    LIMITED,
    QUEUE,
    SELECTED,
    PlanRequest,
    commit_variants,
    ensure_baseline,
    notify_committed,
    params_for,
    plan_text,
    pull_facts,
    recommended,
    restart,
    run_hooks,
    select,
    state_at,
    variant_outcomes,
)
from planner.kernel.runtime.loader import first, foreign_changes
from planner.kernel.runtime.store import Records, Store
from planner.kernel.runtime.view import Runtime, RuntimeView, open_view, run_query
from planner.kernel.settings import Layer, VariantParams, merge_layers
from planner.kernel.vocabulary import DAY_MIN

MAX_BODY_BYTES = 1024 * 1024
MAX_PLUGINS = 64
MAX_EVENTS = 64
MAX_COMPUTES = 2
MAX_OPERATIONS = 2
MAX_COMPLETED_OPERATIONS = 16
MAX_NOTIFICATIONS = 64
OPERATION_TTL_S = 15 * 60
MAX_VARIANTS = 8
MAX_COMPUTE_S = 600
DAY_S = DAY_MIN * 60
RESERVE = "reserve-pool"
ENGINEERS = f"{KERNEL}.engineers"
NEIGHBOURS = 3
EMPTY_DAY = DayState(day_id="", at=0, basis=0, pool=(), engineers=MappingProxyType({}), at_s=0)
LOG = logging.getLogger(__name__)
ROUTING = ("day_id", "plan_id", "at")
COMPUTE = f"{KERNEL}.compute"
SELECT = f"{KERNEL}.select"
RESTART = f"{KERNEL}.restart"
CLOCK = f"{KERNEL}.clock"


@dataclass(frozen=True)
class Rejected:
    """Отказ 422: причины блоков и нарушения валидатора и checks."""

    reasons: tuple[Message, ...] = ()
    violations: tuple[Violation, ...] = ()


class _Variant(BaseModel):
    """Вариант kernel.compute: набор плагинов и настройки слоем поверх слоя plan запроса."""

    model_config = FROZEN

    name: str = Field(default="", max_length=120)
    plugins: tuple[str, ...] | None = Field(default=None, max_length=MAX_PLUGINS)
    settings: dict[str, dict[str, Any]] = {}


class _ComputeArgs(BaseModel):
    """plugins kernel.compute до MAX_PLUGINS, events (id дня или тела) до MAX_EVENTS, variants; прочее у Layer."""

    plugins: tuple[str, ...] | None = Field(default=None, max_length=MAX_PLUGINS)
    events: tuple[str | Event, ...] = Field(default=(), max_length=MAX_EVENTS)
    variants: tuple[_Variant, ...] = Field(default=(), max_length=MAX_VARIANTS)
    recompute_mode: Literal["minimal", "balanced", "free"] | None = None


Answer = Sequence[Change] | Reply | Block
Produce = Callable[[RuntimeView], tuple[str, Answer]]
Groups = tuple[tuple[str, str, tuple[Change, ...]], ...]

_QUEUE = QUEUE


def execute(runtime: Runtime, call: CommandCall, actor: Actor) -> Committed | Conflict | Rejected:
    """reply, conflict, before:command, обработчик, foreign_changes, прошлое и checks, apply, after:command с cause."""
    if call.name in (SELECT, RESTART, saved.SAVE, saved.LOAD, saved.RENAME, saved.DELETE):
        with _QUEUE, runtime.store.transaction():
            return _day_step(runtime, call, actor)
    if call.name in (UNDO, REDO):
        produce = _reversing(call.name == REDO, call.plan_id)
    elif call.name == CLOCK:
        produce = partial(_clocked, call.args.get("at_s"), call.args.get("running"))
    else:
        produce = _handled("commands", call.name, call.args)
    with _QUEUE, runtime.store.transaction():
        return _commit(runtime, call, actor, produce)


def _reversing(redo: bool, plan_id: str | None) -> Produce:
    """Отмена или повтор от имени базы; с plan_id Ctrl+Z отменяет правку или принятие по move_target."""

    def produce(view: RuntimeView) -> tuple[str, Answer]:
        if not redo and plan_id is None:
            entries = view.store.journal(view.day.day_id)
            target = undo_target(entries, view.actor)
            imported = any(entry.seq == target and view.registry.named("importers", entry.action) for entry in entries)
            restarted = target is None and any(entry.action == RESTART for entry in entries)
            if imported or restarted:
                return KERNEL, Block(message(KERNEL, "undo.no-move"))
        kinds = frozenset(kind.cls for kind in view.registry.record_types() if kind.scope == "global")
        statuses = view.registry.statuses.items()
        final = {
            CLOCK, saved.SAVE, saved.LOAD,
            *(f"{id}.{key}" for id, status in statuses for key in status.manifest.irreversible),
        }
        facts = tuple(kind.cls for kind in view.registry.record_types() if kind.plan_fact)
        return KERNEL, reverse(view.store, view.day.day_id, view.actor, redo, kinds, plan_id, final, facts)

    return produce


def _clocked(at_s: Any, running: Any, view: RuntimeView) -> tuple[str, Answer]:
    """kernel.clock: время симуляции дня в Day.fields["clock_s"], оно идёт только вперёд; kernel.clock.back."""
    if running is not None and type(running) is not bool:
        return KERNEL, Block(message(KERNEL, "request.invalid", fields=("args.running",)))
    day = next(day for day in view.store.days() if day.id == view.day.day_id)
    current = _clock_at(view.now, day) if CLOCK_FIELD in day.fields else None
    if at_s is None and running is not None:
        at_s = _clock_at(view.now, day)
    if type(at_s) is not int or not 0 <= at_s < DAY_S:
        return KERNEL, Block(message(KERNEL, "request.invalid", fields=("args.at_s",)))
    if running is not None and current is not None:
        at_s = max(at_s, current)
    if current is not None and at_s < current:
        return KERNEL, Block(message(KERNEL, "clock.back", at=at_s // 60, clock=current // 60))
    fields = {key: value for key, value in day.fields.items() if key != CLOCK_STARTED}
    fields[CLOCK_FIELD] = at_s
    if running:
        fields[CLOCK_STARTED] = view.now
    return KERNEL, [Put(replace(day, fields=fields))]


def _handled(point: str, name: str, *inputs: Any) -> Produce:
    """Обработчик точки commands или intake по полному имени, в виде своего плагина."""

    def produce(view: RuntimeView) -> tuple[str, Answer]:
        found = view.registry.named(point, name)
        if found is None:
            return KERNEL, Block(message(KERNEL, "command.unknown", name=name))
        return found.plugin_id, found.value(*inputs, view.scoped(found.plugin_id))

    return produce


def _commit(
    runtime: Runtime, call: CommandCall, actor: Actor, produce: Produce, step: str = "command", writer: Actor | None = None,
    replay: tuple[CommandCall, Actor] | None = None,
) -> Committed | Conflict | Rejected:
    """Порядок исполнения команды из contracts.md для любого источника изменений."""
    gated = _gated(runtime, call, actor, step, replay)
    if not isinstance(gated, tuple):
        return gated
    view, before = gated
    return _run(runtime, call, view, produce, before, step, writer, replay)


def _gated(
    runtime: Runtime, call: CommandCall, actor: Actor, step: str,
    replay: tuple[CommandCall, Actor] | None = None,
) -> tuple[RuntimeView, Groups] | Committed | Conflict | Rejected:
    """Прежний итог, день и план, версия плана, затем хуки before шага в виде команды."""
    earlier = _replay(runtime.store, *(replay or (call, actor)))
    if earlier is not None:
        return earlier
    place = _place(runtime.store, call.day_id, call.plan_id)
    if isinstance(place, Rejected):
        return place
    day, plan = place
    clash = conflict(plan, call.expected_version) if plan else None
    if clash:
        return clash
    view, before = _before(runtime, call, actor, day, plan, step)
    if isinstance(before, Block):
        return Rejected(reasons=(before.reason,))
    return view, before


def _before(
    runtime: Runtime, call: CommandCall, actor: Actor, day: Day, plan: Plan | None, step: str
) -> tuple[RuntimeView, Block | Groups]:
    """Вид команды в минуту max(at, часы дня) и ответы хуков before шага."""
    view = _open(runtime, actor, day, plan, max((call.at or 0) * 60, clock_s(runtime, day)))
    return view, _hooks(view, f"before:{step}", Moment(f"before:{step}", command=call, plan=plan))


def _day_step(runtime: Runtime, call: CommandCall, actor: Actor) -> Committed | Conflict | Rejected:
    """kernel.select и kernel.restart по правилам команды: повтор, версия, before:command, затем шаг дня."""
    gated = _gated(runtime, call, actor, "command")
    if not isinstance(gated, tuple):
        return gated
    view, before = gated
    if call.name == SELECT:
        done = select(runtime, actor, call.plan_id or "")
    elif call.name == saved.SAVE:
        done = saved.save(runtime, view, call.args)
    elif call.name == saved.LOAD:
        done = saved.load(runtime, view, call.args)
    elif call.name == saved.RENAME:
        done = saved.rename(runtime, view, call.args)
    elif call.name == saved.DELETE:
        done = saved.delete(runtime, view)
    else:
        done = restart(runtime, actor, view.day.day_id)
    if isinstance(done, Block):
        return Rejected(reasons=(done.reason,))
    if isinstance(done, Conflict):
        return done
    day_id = done.day_id if isinstance(done, (Entry, Committed)) else done.id
    seq = done.seq if isinstance(done, (Entry, Committed)) else runtime.store.journal(day_id)[-1].seq
    _journal_groups(runtime, day_id, before, seq)
    if isinstance(done, Committed):
        return _remember(runtime.store, call, actor, done)
    version = view.plan.version if view.plan else None
    committed = Committed(seq=seq, day_id=day_id, plan_id=call.plan_id, version=version)
    return _remember(runtime.store, call, actor, committed)


def _run(
    runtime: Runtime, call: CommandCall, view: RuntimeView, produce: Produce, early: Groups, step: str, writer: Actor | None = None,
    replay: tuple[CommandCall, Actor] | None = None,
) -> Committed | Rejected:
    """Обработчик, шаг event и проверки; пустой список изменений без записи и без новой версии."""
    plugin_id, answer = produce(view)
    if isinstance(answer, Block):
        return Rejected(reasons=(answer.reason,))
    changes, reply = _outcome(answer)
    selection = _selection_reversal(view, call)
    selection_reversal = selection is not None
    facts = tuple(kind.cls for kind in view.registry.record_types() if kind.plan_fact)
    if view.plan is None and not selection_reversal and any(_key(change)[0] in facts for change in changes):
        restored = next(
            (
                change.record
                for change in changes
                if call.name in (UNDO, REDO) and isinstance(change, Put) and isinstance(change.record, Plan)
            ),
            None,
        )
        selected = view.get(Plan, restored.id) if restored is not None else None
        if selected is None:
            selected = _selected(runtime.store, view.day.day_id)
        if selected is not None:
            day = view.get(Day, view.day.day_id)
            view = _open(runtime, view.actor, day, selected, view.day.at_s)
    changes = _versioned(changes, view.plan, runtime.store.records(view.day.day_id))
    events = () if call.name in (UNDO, REDO) else _event_hooks(view, call, "before:event", changes)
    if isinstance(events, Block):
        return Rejected(reasons=(events.reason,))
    refused = _refused(view, plugin_id, changes, selection_reversal)
    if isinstance(refused, Rejected):
        return refused
    if not changes:
        last = max((entry.seq for entry in runtime.store.journal(view.day.day_id)), default=0)
        version = view.plan.version if view.plan else None
        committed = Committed(
            seq=last, day_id=view.day.day_id, plan_id=call.plan_id, version=version, result=reply.result
        )
        original, actor = replay or (call, view.actor)
        return _remember(runtime.store, original, actor, committed, reply.secret)
    if selection is not None:
        _selection_layers(view, call, selection)
    return _apply(runtime, call, view, changes, early + events, reply, step, refused, writer, replay)


def _apply(
    runtime: Runtime,
    call: CommandCall,
    view: RuntimeView,
    changes: tuple[Change, ...],
    early: Groups,
    reply: Reply,
    step: str,
    schedule: Evaluation | None,
    writer: Actor | None = None,
    replay: tuple[CommandCall, Actor] | None = None,
) -> Committed:
    """Запись команды с хуками before, расписание новой версии и итог на диск, затем хуки after (не у отмены)."""
    store, day_id = runtime.store, view.day.day_id
    facts = tuple(kind.cls for kind in view.registry.record_types() if kind.plan_fact)
    reverts = _target(store.journal(day_id), view.actor, call.name, call.plan_id, facts) if call.name in (UNDO, REDO) else None
    entry = store.apply(
        day_id,
        writer or view.actor,
        call.name,
        changes,
        runtime.clock(),
        request_id=call.request_id,
        digest=call.digest(),
        reverts=reverts,
    )
    _journal_groups(runtime, day_id, early, entry.seq)
    plan = _new_plan(changes, view.plan) if view.plan else None
    if plan is not None and schedule is not None:
        store.cache(plan.id, plan.version, schedule)
    version = plan.version if plan else None
    committed = Committed(seq=entry.seq, day_id=day_id, plan_id=call.plan_id, version=version, result=reply.result)
    original, actor = replay or (call, view.actor)
    _remember(store, original, actor, committed, reply.secret)
    if reverts is None:
        after = replace(view, plan=plan, day=replace(view.day, basis=entry.seq))
        _journal_groups(runtime, day_id, _late(call, after, step), entry.seq)
        if step == "import":
            baseline = ensure_baseline(runtime, day_id)
            if isinstance(baseline, (Block, Conflict)):
                raise RuntimeError(baseline)
        store.save()
    return committed


def _journal_groups(runtime: Runtime, day_id: str, groups: Groups, cause: int) -> None:
    """Изменения хуков записями журнала от их плагинов с причиной cause."""
    for hook, plugin_id, group in groups:
        runtime.store.apply(day_id, Actor(kind="plugin", id=plugin_id), hook, group, runtime.clock(), cause=cause)


def _late(call: CommandCall, view: RuntimeView, step: str) -> Groups:
    """Хуки after шага (command или import) после записи; after:event только в расчёте с событиями (ревизия 1.1)."""
    try:
        return _hooks(view, f"after:{step}", Moment(f"after:{step}", command=call, plan=view.plan))
    except Exception:
        LOG.exception("after hooks of %s failed", call.name)
        return ()


def _hooks(view: RuntimeView, hook: str, moment: Moment) -> Block | Groups:
    """run_hooks с именем хука у каждой группы изменений."""
    answer = run_hooks(view, hook, moment)
    if isinstance(answer, Block):
        return answer
    return tuple((hook, plugin_id, changes) for plugin_id, changes in answer if changes)


def _event_hooks(view: RuntimeView, call: CommandCall, hook: str, changes: Sequence[Change]) -> Block | Groups:
    """Шаг event для Put(Event) команды: хуки по каждому событию, первый Block останавливает."""
    groups: Groups = ()
    for event in (change.record for change in changes if isinstance(change, Put)):
        if isinstance(event, Event):
            answer = _hooks(view, hook, Moment(hook, event=event, command=call, plan=view.plan))
            if isinstance(answer, Block):
                return answer
            groups += answer
    return groups


def _event_problems(changes: Sequence[Change]) -> tuple[Message, ...]:
    """Данные событий видов базы по EVENT_DATA, иначе kernel.event.data."""
    events = (change.record for change in changes if isinstance(change, Put) and isinstance(change.record, Event))
    invalid = (event for event in events if not _valid_data(event))
    return tuple(message(KERNEL, "event.data", kind=event.kind, event=event.id) for event in invalid)


def _valid_data(event: Event) -> bool:
    """Данные события проходят модель вида базы; вид плагина проверяет сам плагин."""
    model = EVENT_DATA.get(event.kind)
    if model is None:
        return True
    try:
        model.model_validate(dict(event.data))
    except ValidationError:
        return False
    return True


def _refused(
    view: RuntimeView, plugin_id: str, changes: tuple[Change, ...], selection_reversal: bool = False
) -> Rejected | Evaluation | None:
    """Пределы фактов, владение записями, валидатор и checks; объявленные факты сохраняют конфликты маршрута."""
    plans = () if selection_reversal else _other_plans(changes, view.plan)
    problems = _event_problems(changes) + fact_problems(changes) + plans
    if plugin_id != KERNEL:
        problems += foreign_changes(view.registry, plugin_id, changes, view.store.records(view.day.day_id))
    if problems:
        return Rejected(reasons=problems)
    if selection_reversal or view.plan is None or not changes:
        return None
    evaluation = view.evaluate(_new_plan(changes, view.plan).routes, changes)
    if evaluation.violations and not _plan_facts(view, changes):
        return Rejected(violations=evaluation.violations)
    return evaluation


def _plan_facts(view: RuntimeView, changes: Sequence[Change]) -> bool:
    """Только объявленные факты и прежний план с новой версией сохраняются при конфликте с маршрутом."""
    kinds = {kind.cls for kind in view.registry.record_types() if kind.plan_fact}
    if not any(_key(change)[0] in kinds for change in changes):
        return False
    for change in changes:
        if _key(change)[0] in kinds:
            continue
        if not isinstance(change, Put) or not _is_plan(change.record, view.plan):
            return False
        if replace(change.record, version=view.plan.version) != view.plan:
            return False
    return True


def _other_plans(changes: Sequence[Change], plan: Plan | None) -> tuple[Message, ...]:
    """kernel.plan.other: Put плана, который команда не называет в plan_id."""
    puts = (change.record for change in changes if isinstance(change, Put))
    others = dict.fromkeys(record.id for record in puts if isinstance(record, Plan) and not _is_plan(record, plan))
    return tuple(message(KERNEL, "plan.other", plan=plan_id) for plan_id in others)


def _replay(store: Store, call: CommandCall, actor: Actor) -> Committed | Rejected | None:
    """Прежний итог того же отпечатка по лицу; тот же request_id с другим отпечатком это kernel.request.reused."""
    if store.reply(call.request_id, actor) is None:
        return None
    return store.reply(f"{call.request_id}:{call.digest()}", actor) or _reused(call)


def _reused(call: CommandCall) -> Rejected:
    """422 kernel.request.reused: тот же request_id с другим отпечатком."""
    return Rejected(reasons=(message(KERNEL, "request.reused", request_id=call.request_id),))


def _remember(store: Store, call: CommandCall, actor: Actor, committed: Committed, secret: bool = False) -> Committed:
    """Итог по request_id и с отпечатком у этого лица сразу на диск; секретный итог хранится без result."""
    kept = committed.model_copy(update={"result": {}}) if secret else committed
    store.remember(call.request_id, kept, actor)
    store.remember(f"{call.request_id}:{call.digest()}", kept, actor)
    store.save()
    return committed


def _beside_plan(answer: Answer) -> bool:
    """Ответ операции пишет что-то, кроме планов: такая запись не версия плана."""
    if isinstance(answer, Block):
        return False
    changes = _outcome(answer)[0]
    return not any(isinstance(change, Put) and isinstance(change.record, Plan) for change in changes)


def _unplanned(store: Store, call: CommandCall) -> CommandCall:
    """Вызов в дне плана без плана: запись операции не даёт плану новую версию и не становится отменой лица."""
    place = _place(store, call.day_id, call.plan_id)
    day_id = call.day_id if isinstance(place, Rejected) else place[0].id
    return call.model_copy(update={"day_id": day_id, "plan_id": None, "expected_version": None})


def _place(store: Store, day_id: str | None, plan_id: str | None) -> tuple[Day, Plan | None] | Rejected:
    """День и план команды: день плана, без плана day_id."""
    days = [day for day in store.days() if day_id in (None, day.id)]
    if plan_id is not None:
        plans = ((day, store.records(day.id).get(Plan, plan_id)) for day in days)
        found = next(((day, plan) for day, plan in plans if plan), None)
        return found or Rejected(reasons=(message(KERNEL, "plan.missing", plan=plan_id),))
    if day_id is None or not days:
        return Rejected(reasons=(message(KERNEL, "day.missing", day=str(day_id)),))
    return days[0], None


def in_set(params: VariantParams) -> VariantParams:
    """Параметры только с настройками kernel и плагинов набора: чужие пространства не идут ни в план, ни клиенту."""
    kept = {namespace: values for namespace, values in params.settings.items() if namespace in (KERNEL, *params.plugins)}
    return params.model_copy(update={"settings": kept})


def clock_s(runtime: Runtime, day: Day) -> int:
    """Часы дня в секундах: время симуляции дня, иначе runtime.clock; прошедший день в прошлом, будущий не начат."""
    return _clock_at(runtime.clock(), day)


def _clock_at(now: str, day: Day) -> int:
    if CLOCK_FIELD in day.fields:
        start = day.fields.get(CLOCK_STARTED)
        elapsed = 0 if start is None else max(0, int((datetime.fromisoformat(now) - datetime.fromisoformat(start)).total_seconds()))
        return min(DAY_S - 1, day.fields[CLOCK_FIELD] + elapsed)
    now = datetime.fromisoformat(now)
    today = now.date().isoformat()
    if today != day.date:
        return 0 if today < day.date else DAY_S - 1
    return now.hour * 3600 + now.minute * 60 + now.second


def _open(runtime: Runtime, actor: Actor, day: Day, plan: Plan | None, at_s: int) -> RuntimeView:
    """Вид команды: состояние дня со слоями плана в секунду at_s, параметры плана или слоя деплойера."""
    params = plan.params if plan else merge_layers((runtime.deployer,))
    return open_view(runtime, actor, state_at(runtime, day.id, at_s, plan_id=plan.id if plan else None), params, plan)


def _outcome(answer: Answer) -> tuple[tuple[Change, ...], Reply]:
    """Изменения и ответ для клиента: итог JSON и признак секрета."""
    if isinstance(answer, Reply):
        return tuple(answer.changes), Reply(result=to_jsonable_python(dict(answer.result)), secret=answer.secret)
    return tuple(answer), Reply()


def _versioned(changes: tuple[Change, ...], plan: Plan | None, records: Records) -> tuple[Change, ...]:
    """Put плана получает версию базы; команда с планом без Put плана кладёт его новой версией."""
    bumped = tuple(_bumped(change, records) for change in changes)
    touched = any(isinstance(change, Put) and _is_plan(change.record, plan) for change in changes)
    if plan is None or not changes or touched:
        return bumped
    return (*bumped, _bumped(Put(plan), records))


def _bumped(change: Change, records: Records) -> Change:
    """Put плана с версией на одну больше хранимой."""
    if not isinstance(change, Put) or not isinstance(change.record, Plan):
        return change
    stored = records.get(Plan, change.record.id)
    return Put(replace(change.record, version=stored.version + 1)) if stored else change


def _is_plan(record: object, plan: Plan | None) -> bool:
    """Запись это план команды."""
    return isinstance(record, Plan) and plan is not None and record.id == plan.id


def _new_plan(changes: Sequence[Change], plan: Plan) -> Plan:
    """План команды после изменений."""
    puts = (change.record for change in changes if isinstance(change, Put))
    return next((record for record in puts if _is_plan(record, plan)), plan)


def _moved(store: Store, day_id: str, base: Plan | None, expected_version: int | None) -> Message | None:
    """kernel.conflict, если план-основа в хранилище уже не той версии, которую видел клиент."""
    current = store.records(day_id).get(Plan, base.id) if base else None
    if base is not None and current is None:
        return message(KERNEL, "plan.missing", plan=base.id)
    clash = conflict(current, expected_version) if current else None
    return clash.reason if clash else None


def conflict(plan: Plan, expected_version: int | None) -> Conflict | None:
    """409 с kernel.conflict (plan, expected, actual), если expected_version задана и не равна Plan.version."""
    if expected_version is None or expected_version == plan.version:
        return None
    reason = message(KERNEL, "conflict", plan=plan.id, expected=expected_version, actual=plan.version)
    return Conflict(plan_id=plan.id, expected=expected_version, actual=plan.version, reason=reason)


def reverse(
    store: Store,
    day_id: str,
    actor: Actor,
    redo: bool = False,
    global_kinds: Collection[type] = (),
    plan_id: str | None = None,
    final: Collection[str] = (),
    plan_facts: Collection[type] = (),
) -> tuple[Change, ...] | Block:
    """undo и redo с хуками цели; undo.nothing, undo.no-move, redo.nothing, undo.changed, undo.final у final."""
    entries = store.journal(day_id)
    target = _target(entries, actor, REDO if redo else UNDO, plan_id, plan_facts)
    if target is None:
        return Block(_nothing(redo, plan_id))
    group = [entry for entry in entries if target in (entry.seq, entry.cause)]
    original = next((entry for entry in entries if entry.seq == group[0].reverts), None) if redo else group[0]
    if original is not None and original.action == SELECT and any(
        _key(change)[0] in (Event, StatusFact)
        for entry in entries if entry.seq > max(item.seq for item in group)
        for change in entry.changes
    ):
        return Block(message(KERNEL, "undo.no-move"))
    if group[0].action in final:
        return Block(message(KERNEL, "undo.final"))
    if _changed_later(store, entries, group, actor, global_kinds):
        return Block(message(KERNEL, "undo.changed"))
    return tuple(change for entry in reversed(group) for change in entry.undo)


def _nothing(redo: bool, plan_id: str | None) -> Message:
    """Причина, когда отменять или повторять нечего."""
    if redo:
        return message(KERNEL, "redo.nothing")
    return message(KERNEL, "undo.no-move") if plan_id else message(KERNEL, "undo.nothing")


def _target(
    entries: Sequence[Entry],
    actor: Actor,
    action: str,
    plan_id: str | None = None,
    plan_facts: Collection[type] = (),
) -> int | None:
    """Запись, которую отменяет или повторяет action; с plan_id отмена ищет перенос плана; у команды её нет."""
    if action == UNDO:
        return move_target(entries, actor, plan_id, plan_facts) if plan_id else undo_target(entries, actor)
    return redo_target(entries, actor) if action == REDO else None


def _selection_reversal(view: RuntimeView, call: CommandCall) -> Entry | None:
    """Отмена или повтор выбора относится ко всему дню, включая оба плана и слои выбора."""
    if call.name not in (UNDO, REDO):
        return None
    entries = {entry.seq: entry for entry in view.store.journal(view.day.day_id)}
    facts = tuple(kind.cls for kind in view.registry.record_types() if kind.plan_fact)
    target = _target(tuple(entries.values()), view.actor, call.name, call.plan_id, facts)
    entry = entries.get(target)
    if entry is not None and call.name == REDO:
        entry = entries.get(entry.reverts)
    return entry if entry is not None and entry.action == SELECT else None


def _selection_layers(view: RuntimeView, call: CommandCall, entry: Entry) -> None:
    """Отмена возвращает применённый слой в черновик; повтор снова переносит его в день."""
    plan = next(
        change.record for change in entry.changes
        if isinstance(change, Put) and isinstance(change.record, Plan) and change.record.status == SELECTED
    )
    layers = entry.layers or {plan.id: tuple(change for change in entry.changes if _key(change)[0] is not Plan)}
    for plan_id, layer in layers.items():
        view.store.set_layer(plan_id, layer if call.name == UNDO else ())


def _changed_later(
    store: Store, entries: Sequence[Entry], group: Sequence[Entry], actor: Actor, global_kinds: Collection[type]
) -> bool:
    """Записи группы позже меняли другие лица: в этом дне по журналу, записи global в других днях по last_change."""
    keys = {key for entry in group for key in _keys(entry.changes)}
    own = {entry.seq for entry in entries if entry.actor == actor}
    later = (entry for entry in entries if entry.seq > group[0].seq and own.isdisjoint({entry.seq, entry.cause}))
    shared = (store.last_change(kind, id) for kind, id in keys if kind in global_kinds)
    elsewhere = (place for place in shared if place is not None and place[0] != group[0].day_id)
    return any(keys & _keys(entry.changes) for entry in later) or any(
        _changer(store, *place) != actor for place in elsewhere
    )


def _changer(store: Store, day_id: str, seq: int) -> Actor:
    """Лицо записи журнала seq дня day_id."""
    return store.journal(day_id, seq - 1)[0].actor


def _keys(changes: Sequence[Change]) -> set[tuple[type, str]]:
    """Ключи хранилища, которые трогают изменения."""
    return {_key(change) for change in changes}


def _key(change: Change) -> tuple[type, str]:
    """Вид записи и id изменения."""
    return (type(change.record), change.record.id) if isinstance(change, Put) else (change.kind, change.id)


def ask(runtime: Runtime, name: str, args: Mapping[str, Any], actor: Actor) -> Any:
    """Запрос `<plugin-id>.<key>`: день в минуту args["at"], план args["plan_id"] или выбранный; Query их не видит."""
    view = _query_view(runtime, args, actor)
    if isinstance(view, Rejected):
        return view
    found = view.registry.named("queries", name)
    if found is None:
        return Rejected(reasons=(message(KERNEL, "query.unknown", name=name),))
    if not isinstance(found.value, Query):
        return found.value(args, view.scoped(found.plugin_id))
    own = {key: value for key, value in args.items() if key not in ROUTING}
    try:
        return run_query(found.value, name, own, view.scoped(found.plugin_id))
    except ValueError as error:
        reason = error.args[0] if error.args else None
        if not isinstance(reason, Message):
            raise
        return Rejected(reasons=(reason,))


def export(runtime: Runtime, name: str, args: Mapping[str, Any], actor: Actor, lang: str) -> Export | Rejected:
    """Выгрузка `<plugin-id>.<key>` точки exporters в виде запроса на языке lang; нет такой: kernel.export.unknown."""
    view = _query_view(runtime, args, actor)
    if isinstance(view, Rejected):
        return view
    found = view.registry.named("exporters", name)
    if found is None:
        return Rejected(reasons=(message(KERNEL, "export.unknown", name=name),))
    if view.plan is None:
        return Rejected(reasons=(message(KERNEL, "export.plan-missing"),))
    return found.value(replace(view, lang=lang).scoped(found.plugin_id))


def _query_view(runtime: Runtime, args: Mapping[str, Any], actor: Actor) -> RuntimeView | Rejected:
    """Вид запроса под очередью команд: план из args или выбранный план дня; без дня пустой день и слой деплойера."""
    day_id, plan_id, at = args.get("day_id"), args.get("plan_id"), args.get("at")
    if at is not None and not (type(at) is int and 0 <= at < DAY_MIN):
        return Rejected(reasons=(message(KERNEL, "query.at", at=str(at)),))
    if day_id is None and plan_id is None:
        return open_view(runtime, actor, EMPTY_DAY, merge_layers((runtime.deployer,)))
    with _QUEUE, runtime.store.transaction():
        place = _place(runtime.store, day_id, plan_id)
        if isinstance(place, Rejected):
            return place
        day, plan = place
        plan = plan or _selected(runtime.store, day.id)
        return _open(runtime, actor, day, plan, at * 60 if at is not None else clock_s(runtime, day))


def resolve_actor(view: RuntimeView, token: str | None, session_id: str) -> Actor | None:
    """Без токена Actor("session", session_id), с токеном точка actor по правилу first; никто не ответил: None (401)."""
    if not token:
        return Actor(kind="session", id=session_id)
    return first(view.registry, "actor", view.scoped, lambda resolver, scoped: resolver(token, scoped))


def intake(
    runtime: Runtime, name: str, body: bytes, headers: Mapping[str, str], actor: Actor, day_id: str | None = None
) -> Committed | Rejected:
    """Приём в указанный день или единственный текущий день; устройство должно принадлежать этому дню."""
    if len(body) > MAX_BODY_BYTES:
        return Rejected(reasons=(message(KERNEL, "body.too-large", max_mb=MAX_BODY_BYTES // (1024 * 1024)),))
    with _QUEUE, runtime.store.transaction():
        days = runtime.store.days()
        if day_id is None and actor.kind != "device":
            current = _today(runtime)
            days = (current,) if current is not None else ()
        elif day_id is None:
            later = {day.run_of for day in days}
            days = tuple(day for day in days if day.id not in later and _running(runtime, day, False))
            if len(days) > 1:
                return Rejected(reasons=(message(KERNEL, "intake.day-required"),))
        day = next((day for day in days if day_id in (None, day.id)), None)
        if day is None:
            return Rejected(reasons=(message(KERNEL, "day.missing", day=day_id or _date(runtime)),))
        if day_id is not None and actor.kind == "device" and runtime.store.records(day.id).get(Engineer, actor.subject or "") is None:
            return Rejected(reasons=(message(KERNEL, "intake.engineer", engineer=actor.subject or "", day=day.id),))
        sent = json.dumps([day.id, name, sorted(headers.items())]).encode() + body
        request_id = f"intake:{hashlib.sha256(sent).hexdigest()}"
        earlier = runtime.store.reply(request_id, actor)
        if earlier is not None:
            return earlier
        view = _open(runtime, actor, day, None, clock_s(runtime, day))
        produced = _handled("intake", name, body, headers)(view)
        call = CommandCall(name=name, day_id=day.id, request_id=request_id, args={"changes": _records(produced[1])})
        return _commit(runtime, call, actor, lambda view: produced)


def _records(answer: Answer) -> list[Any]:
    """Записи Put ответа обработчика в виде JSON для хуков before:command; у блока пусто."""
    changes = () if isinstance(answer, Block) else _outcome(answer)[0]
    return [to_jsonable_python(change.record, fallback=str) for change in changes if isinstance(change, Put)]


def tick(runtime: Runtime, since: Mapping[str, int], runner: Operations | None = None) -> dict[str, int]:
    """Часы дней: факты выбранных планов до часов каждого дня, затем автопересчёты при дрейфе; новые since."""
    cursors = dict(since)
    active = []
    with _QUEUE, runtime.store.transaction():
        later = {day.run_of for day in runtime.store.days()}
        for day in runtime.store.days():
            if day.id in later or not _running(runtime, day, clocked=True):
                continue
            plan = _selected(runtime.store, day.id)
            if plan is None:
                continue
            start = cursors.get(day.id, 1 + _last_fact_s(runtime.store.records(day.id)))
            until = clock_s(runtime, day)
            if until > start:
                if pull_facts(_open(runtime, KERNEL_ACTOR, day, plan, start), start, until) is not None:
                    runtime.store.save()
                cursors[day.id] = until
            active.append((day, plan, until))
    if runner is not None:
        for day, plan, until in active:
            _automatic(runtime, runner, day, plan, until)
    return cursors


def _automatic(runtime: Runtime, runner: Operations, day: Day, plan: Plan, at_s: int) -> None:
    """Автоматический пересчёт вне очереди команд при дрейфе или заметке `.stale`; сбой идёт в журнал процесса."""
    try:
        settings = drift.settings(runtime)
        with _QUEUE, runtime.store.transaction():
            found = drift.detect(runtime, day.id, plan, at_s, settings.drift_min)
        if found is not None:
            runner.start_drift(day, plan, found, at_s, settings.drift_cooldown_min)
    except Exception:
        LOG.exception("automatic replan failed")


def _last_fact_s(records: Records) -> int:
    """Секунда последнего факта с поля в дне, без фактов -1."""
    return max((fact.at_s for kind in (PositionFact, StatusFact) for fact in records.all(kind)), default=-1)


def _today(runtime: Runtime, clocked: bool = False) -> Day | None:
    """Запуск без преемника на сегодня (с clocked и с часами симуляции) с выбранным планом, иначе первый."""
    later = {day.run_of for day in runtime.store.days()}
    runs = [day for day in runtime.store.days() if day.id not in later and _running(runtime, day, clocked)]
    return next((day for day in runs if _selected(runtime.store, day.id)), next(iter(runs), None))


def _running(runtime: Runtime, day: Day, clocked: bool) -> bool:
    """День идёт сейчас: его дата сегодня или, с clocked, у него свои часы симуляции."""
    return day.date == _date(runtime) or (clocked and CLOCK_FIELD in day.fields)


def _date(runtime: Runtime) -> str:
    """Сегодняшняя дата по runtime.clock."""
    return datetime.fromisoformat(runtime.clock()).date().isoformat()


def _selected(store: Store, day_id: str) -> Plan | None:
    """Выбранный план дня или None."""
    return next((plan for plan in store.records(day_id).all(Plan) if plan.status == SELECTED), None)


def fact_problems(changes: Sequence[Change]) -> tuple[Message, ...]:
    """Факты в Put: широта в [-90, 90], долгота в [-180, 180], at_s в пределах дня, иначе kernel.fact.range."""
    found: list[Message] = []
    for record in (change.record for change in changes if isinstance(change, Put)):
        if isinstance(record, PositionFact):
            found += _outside("latitude", record.point.lat, -90, 90) + _outside(
                "longitude", record.point.lon, -180, 180
            )
        if isinstance(record, (PositionFact, StatusFact)):
            found += _outside("at_s", record.at_s, 0, DAY_S - 1)
    return tuple(found)


def _outside(name: str, value: float, low: float, high: float) -> list[Message]:
    """kernel.fact.range, если value вне [low, high]."""
    return [] if low <= value <= high else [message(KERNEL, "fact.range", field=name, value=value)]


def _plan_layer(args: Mapping[str, Any]) -> tuple[Layer, tuple[str | Event, ...], tuple[Layer, ...]]:
    """Слой plan, события и слои вариантов из args kernel.compute; что не по схеме, то ValidationError."""
    parsed = _ComputeArgs.model_validate(args)
    layer = {key: value for key, value in args.items() if key not in ("events", "variants", "recompute_mode")} | {"name": "plan"}
    variants = tuple(Layer(name="plan", **item.model_dump(exclude={"name"})) for item in parsed.variants)
    return Layer.model_validate(layer), parsed.events, variants


def _taken(records: Records, given: Sequence[str | Event]) -> tuple[Event, ...] | Message:
    """События расчёта: тела как есть, id из записей дня; нет такого события: kernel.event.missing."""
    found = tuple(item if isinstance(item, Event) else records.get(Event, item) for item in given)
    missing = next((item for item, event in zip(given, found, strict=True) if event is None), None)
    return found if missing is None else message(KERNEL, "event.missing", event=missing)


class Operations(Protocol):
    """Длинные операции процесса: ход и отмена через вид, изменения в конце одной записью по правилам команды."""

    def start(self, call: CommandCall, actor: Actor) -> Operation | Rejected:
        """kernel.compute или точка operations в фоне; тот же request_id лица: прежняя операция, другой отпечаток 422."""

    def start_drift(
        self, day: Day, plan: Plan, found: drift.Drift, at_s: int, cooldown_min: int
    ) -> Operation | None:
        """Автоматический пересчёт выбранного плана по дрейфу, если позволяют пауза, свободные слоты и ожидающий черновик."""

    def start_import(self, key: str, files: Mapping[str, bytes], actor: Actor, day_id: str | None) -> Operation | Rejected:
        """Точка importers с хуками before:import и after:import; без day_id новый день, который не переживёт сбой."""

    def get(self, operation_id: str) -> Operation | None:
        """Состояние операции или None; секретный итог готовой операции отдаётся один раз."""

    def cancel(self, operation_id: str, variant_index: int | None = None) -> Operation | None:
        """Ставит view.cancel операции; итог cancelled без записи изменений."""

    def notifications(self, since: str = "") -> tuple[Notification, ...]:
        """Notification по концу операций после момента since."""


def operations(runtime: Runtime) -> Operations:
    """Исполнитель длинных операций в фоновых потоках, отмена через threading.Event."""
    return _Runner(runtime)


def import_day(runtime: Runtime, day_id: str, filename: str, content: bytes) -> Committed | Conflict | Rejected:
    """Синхронный импорт сценария в день с устойчивым id по тем же правилам, что фоновый импорт."""
    with _QUEUE, runtime.store.transaction():
        today = runtime.store.records(day_id).get(Day, day_id)
        if today is None:
            today = Day(id=day_id, date=datetime.fromisoformat(runtime.clock()).date().isoformat())
            runtime.store.apply(day_id, KERNEL_ACTOR, "kernel.day", (Put(today),), runtime.clock())
        call = CommandCall(name="data-beeline.scenario-json", day_id=day_id, request_id=f"import:{uuid.uuid4().hex}")

        def produce(view: RuntimeView) -> tuple[str, Answer]:
            importer = view.registry.named("importers", call.name)
            if importer is None:
                return KERNEL, Block(message(KERNEL, "operation.unknown", name=call.name))
            return importer.plugin_id, importer.value({filename: content}, view.scoped(importer.plugin_id))

        return _commit(runtime, call, KERNEL_ACTOR, produce, "import")


@dataclass(frozen=True)
class _Runner:
    """Операции процесса в памяти: состояния, флаги отмены и уведомления по концу."""

    runtime: Runtime
    states: dict[str, Operation] = field(default_factory=dict)
    completed: dict[str, float] = field(default_factory=dict)
    cancels: dict[str, threading.Event] = field(default_factory=dict)
    compute_progress: dict[str, _ComputeProgress] = field(default_factory=dict)
    done: list[Notification] = field(default_factory=list)
    started: dict[tuple[Actor, str], tuple[str, str]] = field(default_factory=dict)
    computing: threading.BoundedSemaphore = field(default_factory=lambda: threading.BoundedSemaphore(MAX_COMPUTES))
    starting: threading.Lock = field(default_factory=threading.Lock)
    secrets: dict[str, Operation] = field(default_factory=dict)
    automatic_at: dict[str, int] = field(default_factory=dict)
    state_lock: threading.RLock = field(default_factory=threading.RLock)

    def start(self, call: CommandCall, actor: Actor) -> Operation | Rejected:
        """Операция в фоне, запуски по одному; повтор request_id ничего не запускает; расчётов сразу до MAX_COMPUTES."""
        with self.starting:
            return self._start(call, actor)

    def _start(self, call: CommandCall, actor: Actor, note: Message | None = None) -> Operation | Rejected:
        """Запуск под starting; заметка note есть только у автоматического пересчёта и даёт ему Plan.origin drift."""
        self._prune()
        earlier = self._earlier(call, actor)
        if earlier is not None:
            return earlier
        if self._busy():
            with self.state_lock:
                computes = sum(item.kind == COMPUTE and item.state == "running" for item in self.states.values())
            if call.name == COMPUTE and computes >= MAX_COMPUTES:
                return Rejected(reasons=(message(KERNEL, "compute.busy", limit=MAX_COMPUTES),))
            return Rejected(reasons=(message(KERNEL, "operation.busy", limit=MAX_OPERATIONS),))
        if call.name == COMPUTE:
            layer, events, variants = _plan_layer(call.args)
            before = self._gate(call, actor)
            if isinstance(before, Rejected):
                return before
            if not self.computing.acquire(blocking=False):
                return Rejected(reasons=(message(KERNEL, "compute.busy", limit=MAX_COMPUTES),))
            run = partial(self._compute, call, layer, events, variants, before, note)
        else:
            run = partial(self._operation, call, "operations", (dict(call.args),), "command")
        return self._started(call, actor, self._launch(call.name, actor, run))

    def _gate(self, call: CommandCall, actor: Actor) -> Rejected | Groups:
        """before:command расчёта до запуска с изменениями для записи плана; нет дня или плана: failed позже."""
        place = _place(self.runtime.store, call.day_id, call.plan_id)
        if isinstance(place, Rejected):
            return ()
        with _QUEUE, self.runtime.store.transaction():
            before = _before(self.runtime, call, actor, *place, "command")[1]
        return Rejected(reasons=(before.reason,)) if isinstance(before, Block) else before

    def _earlier(self, call: CommandCall, actor: Actor) -> Operation | Rejected | None:
        """Идущая или готовая операция того же отпечатка, итог из хранилища, другой отпечаток kernel.request.reused."""
        with self.state_lock:
            digest, known = self.started.get((actor, call.request_id), ("", ""))
            operation = self.states.get(known)
            if operation is not None and operation.state in ("running", "done"):
                return operation if digest == call.digest() else _reused(call)
            replayed = _replay(self.runtime.store, call, actor)
            if not isinstance(replayed, Committed):
                return replayed
            note = self._limited(replayed) if call.name == COMPUTE else None
            done = self._done(Operation(id=uuid.uuid4().hex, kind=call.name, actor=actor), replayed, note)
            self.states[done.id] = done
            self.completed[done.id] = time.monotonic()
            self._prune()
            return self._started(call, actor, done)

    def _started(self, call: CommandCall, actor: Actor, operation: Operation) -> Operation:
        """Операция под request_id и отпечатком лица."""
        with self.state_lock:
            self.started[(actor, call.request_id)] = (call.digest(), operation.id)
        return operation

    def start_drift(
        self, day: Day, plan: Plan, found: drift.Drift, at_s: int, cooldown_min: int
    ) -> Operation | None:
        """Автоматический пересчёт выбранного плана при всех свободных слотах расчёта, без паузы и ожидающего черновика."""
        with self.starting:
            last = self.automatic_at.get(day.id)
            if last is not None and at_s - last < cooldown_min * 60:
                return None
            if any(item.kind == COMPUTE and item.state == "running" for item in self.states.values()):
                return None
            if drift.pending(self.runtime, day.id, plan.id) is not None:
                return None
            settings = {
                **plan.params.settings,
                KERNEL: {**plan.params.settings.get(KERNEL, {}), "from_scratch": False},
            }
            call = CommandCall(
                name=COMPUTE,
                day_id=day.id,
                plan_id=plan.id,
                expected_version=plan.version,
                request_id=f"drift:{day.id}:{at_s}",
                args={"plugins": list(plan.params.plugins), "settings": settings},
            )
            started = self._start(call, KERNEL_ACTOR, found.reason)
            if isinstance(started, Rejected):
                return None
            self.automatic_at[day.id] = at_s
            return started

    def start_import(self, key: str, files: Mapping[str, bytes], actor: Actor, day_id: str | None) -> Operation | Rejected:
        """Импортёр в фоне с хуками before:import и after:import; без day_id сначала пустой день с новым id."""
        with self.starting:
            self._prune()
            if self._busy():
                return Rejected(reasons=(message(KERNEL, "operation.busy", limit=MAX_OPERATIONS),))
            return self._import(key, files, actor, day_id)

    def _import(self, key: str, files: Mapping[str, bytes], actor: Actor, day_id: str | None) -> Operation:
        """Импорт под starting после проверки свободного места."""
        created = None
        if day_id is None:
            today = datetime.fromisoformat(self.runtime.clock()).date().isoformat()
            created = Day(id=uuid.uuid4().hex, date=today)
            self._write(created.id, "kernel.day", Put(created))
        call = CommandCall(name=key, day_id=day_id or created.id, request_id=f"import:{uuid.uuid4().hex}")
        return self._launch(key, actor, partial(self._operation, call, "importers", (dict(files),), "import"), created)

    def _write(self, day_id: str, action: str, *changes: Change) -> None:
        """Изменения от базы одной записью журнала под очередью команд и сразу на диск."""
        with _QUEUE, self.runtime.store.transaction():
            self.runtime.store.apply(day_id, KERNEL_ACTOR, action, changes, self.runtime.clock())
            self.runtime.store.save()

    def _launch(
        self, kind: str, actor: Actor, run: Callable[[Operation], Operation], created: Day | None = None
    ) -> Operation:
        """Состояние, флаг отмены и поток операции."""
        operation = Operation(id=uuid.uuid4().hex, kind=kind, actor=actor)
        with self.state_lock:
            self.states[operation.id] = operation
            self.cancels[operation.id] = threading.Event()
        threading.Thread(target=self._work, args=(operation, run, created), daemon=True).start()
        return operation

    def get(self, operation_id: str) -> Operation | None:
        """Состояние операции или None; секретный итог готовой операции отдаётся один раз."""
        with self.state_lock:
            self._prune()
            operation = self.states.get(operation_id)
            if operation is None or operation.state != "done":
                return operation
            return self.secrets.pop(operation_id, operation)

    def _busy(self) -> bool:
        """Общий предел работающих операций, импортов и расчётов без очереди ожидания."""
        with self.state_lock:
            return sum(operation.state == "running" for operation in self.states.values()) >= MAX_OPERATIONS

    def _prune(self) -> None:
        """Удаление завершённых операций по сроку и количеству вместе с отменой, секретами и связями запросов."""
        with self.state_lock:
            old = set(sorted(self.completed, key=self.completed.get)[:-MAX_COMPLETED_OPERATIONS])
            old.update(key for key, at in self.completed.items() if time.monotonic() - at > OPERATION_TTL_S)
            for key in old:
                self.states.pop(key, None)
                self.completed.pop(key, None)
                self.cancels.pop(key, None)
                self.secrets.pop(key, None)
                self.compute_progress.pop(key, None)
            for key, value in tuple(self.started.items()):
                if value[1] in old:
                    self.started.pop(key)

    def cancel(self, operation_id: str, variant_index: int | None = None) -> Operation | None:
        """Ставит флаг отмены; итог cancelled запишет поток операции."""
        if variant_index is not None:
            progress = self.compute_progress.get(operation_id)
            if progress is not None:
                progress.cancel(variant_index)
        elif operation_id in self.cancels:
            self.cancels[operation_id].set()
        return self.get(operation_id)

    def notifications(self, since: str = "") -> tuple[Notification, ...]:
        """Уведомления позже момента since."""
        return tuple(note for note in self.done if note.at > since)

    def _work(self, operation: Operation, run: Callable[[Operation], Operation], created: Day | None) -> None:
        """Итог операции и уведомление, кроме неудачного автопересчёта; сбой это failed, созданный под неё день удаляется."""
        try:
            ended = run(operation)
        except Exception:
            ended = operation.model_copy(update={"state": "failed", "message": self._failed(operation.kind)})
        if created is not None and ended.state != "done":
            self._write(created.id, "kernel.day", Delete(Day, created.id))
        with self.state_lock:
            self.states[operation.id] = ended
            self.completed[operation.id] = time.monotonic()
            self._prune()
            if operation.actor == KERNEL_ACTOR and ended.state != "done":
                return
            self.done.append(Notification(id=uuid.uuid4().hex, at=self.runtime.clock(), message=ended.message))
            del self.done[:-MAX_NOTIFICATIONS]

    def _operation(self, call: CommandCall, point: str, inputs: tuple, step: str, operation: Operation) -> Operation:
        """Обработчик точки вне очереди, запись по правилам команды; запись операции без плана от плагина и без плана."""
        with _QUEUE, self.runtime.store.transaction():
            gated = _gated(self.runtime, call, operation.actor, step)
        if isinstance(gated, Committed):
            return self._done(operation, gated)
        if not isinstance(gated, tuple):
            reason = gated.reason if isinstance(gated, Conflict) else gated.reasons[0]
            return operation.model_copy(update={"state": "failed", "message": reason})
        view, _ = gated
        answer = self._answer(operation, call, point, inputs, view)
        if point != "operations" or not _beside_plan(answer[1]):
            return self._end(operation, call, answer, step)
        return self._end(operation, call, answer, step, Actor(kind="plugin", id=answer[0]))

    def _compute(
        self,
        call: CommandCall,
        layer: Layer,
        events: tuple[str | Event, ...],
        variants: tuple[Layer, ...],
        before: Groups,
        note: Message | None,
        operation: Operation,
    ) -> Operation:
        """kernel.compute: Committed рекомендуемого плана; отмена до записи cancelled, отказ failed, оба без событий."""
        cancel = self.cancels[operation.id]
        try:
            written = self._computed(call, layer, events, variants, before, note, operation, cancel)
        finally:
            self.computing.release()
        if isinstance(written, Committed):
            return self._done(operation, written, self._limited(written))
        if cancel.is_set():
            return self.states[operation.id].model_copy(update={"state": "cancelled", "message": message(KERNEL, "cancelled")})
        return self.states[operation.id].model_copy(update={"state": "failed", "message": written})

    def _computed(
        self,
        call: CommandCall,
        layer: Layer,
        given: tuple[str | Event, ...],
        variants: tuple[Layer, ...],
        before: Groups,
        note: Message | None,
        operation: Operation,
        cancel: threading.Event,
    ) -> Committed | Message:
        """Варианты от основы или с нуля, ход в операцию, запись всех с хуками before; итог это рекомендуемый план."""
        actor = operation.actor
        place = _place(self.runtime.store, call.day_id, call.plan_id)
        if isinstance(place, Rejected):
            return place.reasons[0]
        events = _taken(self.runtime.store.records(place[0].id), given)
        if isinstance(events, Message):
            return events
        day, base = place
        mode = _ComputeArgs.model_validate(call.args).recompute_mode
        if mode is not None and base is None:
            return message(KERNEL, "plan.missing", plan=call.plan_id or "")
        if mode is not None:
            inherited = Layer(name="plan", plugins=base.params.plugins, settings=base.params.settings)
            settings = {key: {**inherited.settings.get(key, {}), **layer.settings.get(key, {})} for key in inherited.settings.keys() | layer.settings.keys()}
            settings[KERNEL] = {**settings.get(KERNEL, {}), "from_scratch": mode == "free"}
            if mode == "minimal" and "stability" in (layer.plugins or inherited.plugins):
                settings["stability"] = {**settings.get("stability", {}), "price_m": 300_000, "quiet_price_m": 300_000}
            layer = Layer(name="plan", plugins=layer.plugins if layer.plugins is not None else inherited.plugins, settings=settings)
        params = self._variant_params(layer, variants)
        if isinstance(params, Message):
            return params
        if mode == "minimal":
            params = tuple(item.model_copy(update={"settings": {**item.settings, "manual-edit": {**item.settings["manual-edit"], "preserve_removed": True}}}) if "manual-edit" in item.plugins else item for item in params)
        moved = _moved(self.runtime.store, day.id, base, call.expected_version)
        if moved is not None:
            return moved
        at_s = max((call.at or 0) * 60, clock_s(self.runtime, day))
        base_id = base.id if base else None
        request = PlanRequest(
            day_id=day.id,
            actor=actor,
            params=params[0],
            events=events,
            base_id=base_id,
            origin="recompute" if mode else (drift.ORIGIN if note else ("event" if events else "engine")),
            at_s=at_s,
            notes=() if note is None else (note,),
            name=plan_text(self.runtime, params[0], message(KERNEL, "plan.name-recompute", name=base.name)) if mode else "",
        )
        plans = NEIGHBOURS if _neighbouring(request) and not variants and note is None and mode is None else 1
        if plans * sum(item.settings[KERNEL]["time_limit_s"] for item in params) > MAX_COMPUTE_S:
            return message(KERNEL, "compute.budget", max_s=MAX_COMPUTE_S)
        names = tuple(item.name for item in _ComputeArgs.model_validate(call.args).variants)
        progress = _ComputeProgress(self, operation.id, tuple(item.settings[KERNEL]["time_limit_s"] for item in params) * plans, params, names)
        self.compute_progress[operation.id] = progress
        try:
            calculated = variant_outcomes(self.runtime, request, params, cancel, progress.report, observe=progress.observe, names=names, cancel_for=progress.cancel_for, preview=progress.preview)
            if isinstance(calculated, Block):
                return calculated.reason
            if not calculated:
                cancel.set()
                return message(KERNEL, "cancelled")
            if plans > 1:
                calculated = _with_neighbours(self.runtime, calculated, cancel, progress)
                if isinstance(calculated, Block):
                    return calculated.reason
        finally:
            progress.stop()
            self.compute_progress.pop(operation.id, None)
        if mode == "minimal":
            saved = []
            for asked, outcome in calculated:
                settings = asked.params.settings
                if "manual-edit" in asked.params.plugins:
                    settings = {**settings, "manual-edit": {key: value for key, value in settings["manual-edit"].items() if key != "preserve_removed"}}
                saved.append((replace(asked, params=asked.params.model_copy(update={"settings": settings})), outcome))
            calculated = tuple(saved)
        calculated = _named(self.runtime, calculated)
        with _QUEUE, self.runtime.store.transaction():
            if cancel.is_set():
                return message(KERNEL, "cancelled")
            moved = _moved(self.runtime.store, day.id, base, call.expected_version)
            if moved is not None:
                return moved
            plans = commit_variants(self.runtime, calculated, persist=False)
            if not isinstance(plans, tuple):
                return plans.reason
            best = recommended(self.runtime, plans)
            seq = max(entry.seq for entry in self.runtime.store.journal(day.id))
            _journal_groups(self.runtime, day.id, before, seq)
            result = {"plans": [plan.id for plan in plans]}
            committed = Committed(seq=seq, day_id=day.id, plan_id=best.id, version=best.version, result=result)
            _remember(self.runtime.store, call, actor, committed)
            notify_committed(self.runtime, plans)
            return committed

    def _variant_params(self, layer: Layer, variants: tuple[Layer, ...]) -> tuple[VariantParams, ...] | Message:
        """params_for слоя plan и слоя каждого варианта поверх него в наборе."""
        overlays = tuple((layer, item) for item in variants) or ((layer,),)
        found = tuple(params_for(self.runtime, layers) for layers in overlays)
        blocked = next((item for item in found if isinstance(item, Block)), None)
        if blocked is not None:
            return blocked.reason
        return tuple(in_set(item) for item in found)

    def _answer(self, operation: Operation, call: CommandCall, point: str, inputs: tuple, view: RuntimeView) -> tuple[str, Answer]:
        """Ответ обработчика операции с ходом через on_report и отменой через cancel."""
        found = view.registry.named(point, call.name)
        if found is None:
            return KERNEL, Block(message(KERNEL, "operation.unknown", name=call.name))
        report = partial(self._report, operation.id)
        scoped = replace(view, cancel=self.cancels[operation.id], on_report=report).scoped(found.plugin_id)
        return found.plugin_id, found.value(*inputs, scoped)

    def _end(
        self,
        operation: Operation,
        call: CommandCall,
        answer: tuple[str, Answer],
        step: str,
        writer: Actor | None = None,
    ) -> Operation:
        """Итог: cancelled без записи, отказ failed с причиной, иначе одна запись журнала от writer или лица и done."""
        if self.cancels[operation.id].is_set():
            return self.states[operation.id].model_copy(update={"state": "cancelled", "message": message(KERNEL, "cancelled")})
        if isinstance(answer[1], Block):
            return operation.model_copy(update={"state": "failed", "message": answer[1].reason})
        with _QUEUE, self.runtime.store.transaction():
            if self.cancels[operation.id].is_set():
                return self.states[operation.id].model_copy(update={"state": "cancelled", "message": message(KERNEL, "cancelled")})
            unplanned = _unplanned(self.runtime.store, call) if writer else call
            replay = (call, operation.actor) if writer else None
            outcome = _commit(self.runtime, unplanned, operation.actor, lambda view: answer, step, writer, replay)
        if not isinstance(outcome, Committed):
            return operation.model_copy(update={"state": "failed", "message": self._failed(call.name)})
        return self._done(operation, outcome, secret=isinstance(answer[1], Reply) and answer[1].secret)

    def _limited(self, committed: Committed) -> Message | None:
        """Пометка kernel.search.limited из заметок записанного плана или None."""
        plan = self.runtime.store.records(committed.day_id).get(Plan, committed.plan_id)
        return next((note for note in plan.notes if note.key == LIMITED), None) if plan else None

    def _done(
        self, operation: Operation, committed: Committed, note: Message | None = None, secret: bool = False
    ) -> Operation:
        """Операция done с Committed; сообщение note или kernel.operation.done; секретный итог ждёт первого get."""
        done = note or message(KERNEL, "operation.done", kind=operation.kind)
        ended = operation.model_copy(
            update={"state": "done", "progress": 1, "message": done, "result": committed.model_dump_json()}
        )
        if not secret:
            return ended
        self.secrets[operation.id] = ended
        return ended.model_copy(update={"result": committed.model_copy(update={"result": {}}).model_dump_json()})

    def _report(self, operation_id: str, fraction: float, note: Message | None = None) -> None:
        """Ход операции из view.report; ход не убывает, хотя новая попытка расчёта начинает свой ход с нуля."""
        with self.state_lock:
            current = self.states[operation_id]
            progress = max(fraction, current.progress or 0)
            self.states[operation_id] = current.model_copy(update={"progress": progress, "message": note})

    def _failed(self, kind: str) -> Message:
        """Причина сбоя операции."""
        return message(KERNEL, "operation.failed", kind=kind)


@dataclass(frozen=True)
class _VariantCancel:
    batch: threading.Event
    variant: threading.Event

    def is_set(self) -> bool:
        return self.batch.is_set() or self.variant.is_set()

    def wait(self, timeout: float | None = None) -> bool:
        deadline = None if timeout is None else time.monotonic() + timeout
        while not self.is_set():
            remaining = 0.05 if deadline is None else min(0.05, deadline - time.monotonic())
            if remaining <= 0:
                return self.is_set()
            self.variant.wait(remaining)
        return True


class _ComputeProgress:
    def __init__(self, runner: _Runner, operation_id: str, budgets: tuple[float, ...], params: tuple[VariantParams, ...] = (), names: tuple[str, ...] = ()) -> None:
        self.runner = runner
        self.operation_id = operation_id
        self.budgets = budgets
        self.index = 0
        self.started = 0.0
        self.elapsed = 0.0
        self.fraction = 0.0
        self.name = ""
        self.previews: list[dict[str, Any]] = []
        self.variants: list[dict[str, Any]] = []
        for index, budget in enumerate(budgets):
            name = names[index] if index < len(names) else ""
            if not name and params:
                name = self._name(params[min(index, len(params) - 1)])
                if index >= len(params):
                    key = "plan.name-fewer" if index == 1 else "plan.name-more"
                    name = plan_text(runner.runtime, params[0], message(KERNEL, key))
            self.variants.append({"index": index + 1, "name": name, "state": "queued", "progress": 0.0, "remaining_s": math.ceil(budget)})
        self.cancels = [threading.Event() for _ in budgets]
        self.stopped = threading.Event()
        self.thread: threading.Thread | None = None
        if self.variants:
            self._publish()

    def cancel_for(self, index: int) -> _VariantCancel:
        return _VariantCancel(self.runner.cancels[self.operation_id], self.cancels[self.index - 1])

    def cancel(self, index: int) -> None:
        with self.runner.state_lock:
            if 1 <= index <= len(self.variants) and self.variants[index - 1]["state"] in ("queued", "running"):
                self.cancels[index - 1].set()
                self.variants[index - 1].update(state="cancelled", remaining_s=0)
                self._publish()

    def observe(self, request: PlanRequest, outcome: Outcome | Block | None) -> bool:
        with self.runner.state_lock:
            if outcome is None:
                self.index += 1
                self.started = time.monotonic()
                self.fraction = 0
                self.name = request.name or self.variants[self.index - 1]["name"] or self._name(request.params)
                row = self.variants[self.index - 1]
                row.update(name=self.name, state="cancelled" if self.cancels[self.index - 1].is_set() else "running")
                self._publish()
                if self.thread is None:
                    self.thread = threading.Thread(target=self._tick, daemon=True)
                    self.thread.start()
                return True
            self.finish()
            cancelled = self.runner.cancels[self.operation_id].is_set() or self.cancels[self.index - 1].is_set()
            if isinstance(outcome, Block) or cancelled:
                self.variants[self.index - 1].update(state="cancelled" if cancelled else "failed", remaining_s=0)
                self.previews = [item for item in self.previews if item["variant_index"] != self.index]
            else:
                self.variants[self.index - 1].update(state="done", progress=1.0, remaining_s=0)
                self.preview(request, outcome)
            self._publish()
            return not cancelled

    def preview(self, request: PlanRequest, outcome: Outcome) -> None:
        with self.runner.state_lock:
            if self.cancels[self.index - 1].is_set():
                return
            built = self._preview(request, outcome)
            self.previews = [item for item in self.previews if item["variant_index"] != self.index] + [built]
            self._publish()

    def _name(self, params: VariantParams) -> str:
        if "load-balance" in params.plugins:
            note = message(KERNEL, "compute.name-balanced")
        elif params.settings.get("rating", {}).get("priority"):
            note = message(KERNEL, "compute.name-rating")
        elif FLEET in params.plugins and params.settings.get(FLEET, {}).get("min_engineers", True):
            note = message(KERNEL, "compute.name-engineers")
        else:
            note = message(KERNEL, "compute.name-distance")
        return plan_text(self.runner.runtime, params, note)

    def report(self, fraction: float, note: Message | None = None) -> None:
        with self.runner.state_lock:
            self.fraction = max(self.fraction, min(max(fraction, 0), 1))
            self._publish()

    def resize(self, count: int) -> None:
        with self.runner.state_lock:
            self.budgets = self.budgets[:count]
            self.variants = self.variants[:count]
            self._publish()

    def finish(self) -> None:
        with self.runner.state_lock:
            self.elapsed += min(self.budgets[self.index - 1], max(time.monotonic() - self.started, self.fraction * self.budgets[self.index - 1]))
            self.started = 0

    def _publish(self) -> None:
        budget = self.budgets[self.index - 1]
        current = min(budget, max(time.monotonic() - self.started, self.fraction * budget)) if self.started else 0
        if self.index and self.started:
            row = self.variants[self.index - 1]
            if row["state"] in ("queued", "running"):
                row.update(progress=min(current / budget, 0.99), remaining_s=math.ceil(max(0, budget - current)))
        remaining = sum(row["remaining_s"] for row in self.variants)
        note = message(KERNEL, "compute.progress", name=self.name, index=self.index, total=len(self.budgets), remaining_s=remaining)
        self.runner._report(self.operation_id, min((self.elapsed + current) / sum(self.budgets), 0.99), note)
        operation = self.runner.states[self.operation_id]
        result = {"variant_total": len(self.budgets), "variant_index": self.index, "variant_label": self.name, "variants": self.variants, "previews": self.previews}
        self.runner.states[self.operation_id] = operation.model_copy(update={"result": json.dumps(result, ensure_ascii=False)})

    def _preview(self, request: PlanRequest, outcome: Outcome) -> dict[str, Any]:
        from planner.kernel.runtime.read.plan import engineer_view, order_view

        runtime = self.runner.runtime
        state = state_at(runtime, request.day_id, request.at_s or 0, outcome.changes, request.base_id, outcome.plan.basis)
        view = open_view(runtime, request.actor, state, request.params, outcome.plan)
        orders = tuple(order_view(order, outcome.instance) for order in view.all(Order))
        engineers = tuple(engineer_view(view, engineer, outcome.instance) for engineer in view.all(Engineer))
        preview = {"variant_index": self.index, "name": self.name, "plan": outcome.plan, "metrics": outcome.evaluation.metrics, "routes": outcome.evaluation.routes, "unassigned": [{"order_id": order_id, "reason": None} for order_id in outcome.evaluation.unassigned], "orders": orders, "engineers": engineers}
        return to_jsonable_python(preview, fallback=dict)

    def _tick(self) -> None:
        while not self.stopped.wait(0.1):
            with self.runner.state_lock:
                self._publish()

    def stop(self) -> None:
        self.stopped.set()
        if self.thread is not None:
            self.thread.join()
        if self.runner.cancels[self.operation_id].is_set() or any(row["state"] == "failed" for row in self.variants):
            with self.runner.state_lock:
                for row in self.variants:
                    if row["state"] in ("queued", "running"):
                        row.update(state="cancelled", remaining_s=0)
                self._publish()


def _neighbouring(request: PlanRequest) -> bool:
    """Набор с fleet-size без событий и reserve-pool допускает соседние варианты по числу инженеров."""
    plugins = request.params.plugins
    return FLEET in plugins and RESERVE not in plugins and not request.events


def _named(
    runtime: Runtime, calculated: tuple[tuple[PlanRequest, Outcome], ...]
) -> tuple[tuple[PlanRequest, Outcome], ...]:
    """Имена планов группы: первый как одиночный расчёт, соседи по числу инженеров, у прочих вариантов номер."""
    if len(calculated) < 2:
        return calculated
    base = _metric(calculated[0][1], ENGINEERS)
    return tuple(
        (request, outcome)
        if index == 1 or request.name
        else (replace(request, name=_group_name(runtime, request, index, base)), outcome)
        for index, (request, outcome) in enumerate(calculated, start=1)
    )


def _group_name(runtime: Runtime, request: PlanRequest, index: int, base: int) -> str:
    """Название варианта группы по месту в наборе и числу инженеров относительно первого плана."""
    count = request.params.settings.get(FLEET, {}).get(FLEET_COUNT)
    if count is not None and count < base:
        return plan_text(runtime, request.params, message(KERNEL, "plan.name-fewer"))
    if count is not None and count > base:
        return plan_text(runtime, request.params, message(KERNEL, "plan.name-more"))
    return plan_text(runtime, request.params, message(KERNEL, "plan.name-variant", number=index))


def _with_neighbours(
    runtime: Runtime, calculated: tuple[tuple[PlanRequest, Outcome], ...], cancel: threading.Event, progress: _ComputeProgress
) -> tuple[tuple[PlanRequest, Outcome], ...] | Block:
    """План X и соседи X-1 и X+1 с его группой и родителем; крайние пропускаются, несчитанный сосед даёт заметку X."""
    if len(calculated) != 1:
        return calculated
    request, outcome = calculated[0]
    count = _metric(outcome, ENGINEERS)
    numbers = (count - 1, count + 1)
    wanted = tuple(number for number in numbers if 1 <= number <= _open_engineers(outcome))
    progress.resize(1 + len(wanted))
    if not wanted:
        return calculated
    group_id = request.group_id or uuid.uuid4().hex
    parent_id = outcome.plan.id or uuid.uuid4().hex
    found = []
    skipped: list[Message] = []
    for index, number in enumerate(numbers):
        if number not in wanted:
            continue
        if cancel.is_set():
            return Block(message(KERNEL, "cancelled"))
        params = _with_engineers(request.params, number)
        name = _group_name(runtime, replace(request, params=params), index + 2, count)
        neighbour = replace(request, params=params, name=name)
        answers = variant_outcomes(runtime, neighbour, (params,), cancel, progress.report, observe=progress.observe, cancel_for=progress.cancel_for, preview=progress.preview)
        if isinstance(answers, Block) and cancel.is_set():
            return answers
        if isinstance(answers, Block):
            skipped.append(message(KERNEL, "neighbour.skipped", engineers=number))
            continue
        if not answers:
            continue
        asked, answer = answers[0]
        found.append(
            (
                replace(asked, base_id=parent_id, group_id=group_id),
                replace(answer, plan=replace(answer.plan, parent_id=parent_id)),
            )
        )
    plan = replace(outcome.plan, id=parent_id, notes=(*outcome.plan.notes, *skipped))
    return ((replace(request, group_id=group_id), replace(outcome, plan=plan)), *found)


def _with_engineers(params: VariantParams, count: int) -> VariantParams:
    """Параметры плана с заданным числом инженеров fleet-size."""
    settings = {**params.settings, FLEET: {**params.settings.get(FLEET, {}), FLEET_COUNT: count}}
    return params.model_copy(update={"settings": settings})


def _metric(outcome: Outcome, key: str) -> int:
    """Значение показателя оценки по ключу, иначе ноль."""
    return int(next((item.value for item in outcome.evaluation.metrics if item.key == key), 0))


def _open_engineers(outcome: Outcome) -> int:
    """Число инженеров, которых план может занять: маршруты экземпляра расчёта и уже занятые в плане."""
    used = {engineer_id for engineer_id, orders in outcome.plan.routes.items() if orders}
    return len(used | {spec.id for spec in outcome.instance.routes})
