"""Команды (Б5b): исполнение по порядку контракта, отмена и повтор по лицу, длинные операции, лицо по токену, intake."""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import uuid
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from functools import partial
from types import MappingProxyType
from typing import Any, Protocol

from pydantic import ValidationError
from pydantic_core import to_jsonable_python

from planner.kernel import KERNEL
from planner.kernel.api import Moment, Query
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
from planner.kernel.records import EVENT_DATA, Day, DayState, Event, Plan, PositionFact, StatusFact
from planner.kernel.runtime.day import KERNEL_ACTOR, QUEUE, SELECTED, run_hooks, state_at
from planner.kernel.runtime.loader import first, foreign_changes
from planner.kernel.runtime.store import Records, Store
from planner.kernel.runtime.view import Runtime, RuntimeView, open_view, run_query
from planner.kernel.settings import merge_layers
from planner.kernel.vocabulary import DAY_MIN

MAX_BODY_BYTES = 1024 * 1024
DAY_S = DAY_MIN * 60
EMPTY_DAY = DayState(day_id="", at=0, basis=0, pool=(), engineers=MappingProxyType({}), at_s=0)
LOG = logging.getLogger(__name__)
ROUTING = ("day_id", "plan_id", "at")


@dataclass(frozen=True)
class Rejected:
    """Отказ 422: причины блоков и нарушения валидатора и checks."""

    reasons: tuple[Message, ...] = ()
    violations: tuple[Violation, ...] = ()


Answer = Sequence[Change] | Reply | Block
Produce = Callable[[RuntimeView], tuple[str, Answer]]
Groups = tuple[tuple[str, str, tuple[Change, ...]], ...]

_QUEUE = QUEUE


def execute(runtime: Runtime, call: CommandCall, actor: Actor) -> Committed | Conflict | Rejected:
    """reply, conflict, before:command, обработчик, foreign_changes, прошлое и checks, apply, after:command с cause."""
    reversing = _reversing(call.name == REDO, call.plan_id)
    produce = reversing if call.name in (UNDO, REDO) else _handled("commands", call.name, call.args)
    with _QUEUE:
        return _commit(runtime, call, actor, produce)


def _reversing(redo: bool, plan_id: str | None) -> Produce:
    """Отмена или повтор от имени базы; с plan_id отмена это Ctrl+Z редактора по move_target."""

    def produce(view: RuntimeView) -> tuple[str, Answer]:
        kinds = frozenset(kind.cls for kind in view.registry.record_types() if kind.scope == "global")
        return KERNEL, reverse(view.store, view.day.day_id, view.actor, redo, kinds, plan_id)

    return produce


def _handled(point: str, name: str, *inputs: Any) -> Produce:
    """Обработчик точки commands или intake по полному имени, в виде своего плагина."""

    def produce(view: RuntimeView) -> tuple[str, Answer]:
        found = view.registry.named(point, name)
        if found is None:
            return KERNEL, Block(message(KERNEL, "command.unknown", name=name))
        return found.plugin_id, found.value(*inputs, view.scoped(found.plugin_id))

    return produce


def _commit(
    runtime: Runtime, call: CommandCall, actor: Actor, produce: Produce, step: str = "command"
) -> Committed | Conflict | Rejected:
    """Порядок исполнения команды из contracts.md для любого источника изменений."""
    earlier = _replay(runtime.store, call, actor)
    if earlier is not None:
        return earlier
    place = _place(runtime.store, call.day_id, call.plan_id)
    if isinstance(place, Rejected):
        return place
    day, plan = place
    clash = conflict(plan, call.expected_version) if plan else None
    if clash:
        return clash
    view = _open(runtime, actor, day, plan, max((call.at or 0) * 60, clock_s(runtime, day)))
    before = _hooks(view, f"before:{step}", Moment(f"before:{step}", command=call, plan=plan))
    if isinstance(before, Block):
        return Rejected(reasons=(before.reason,))
    return _run(runtime, call, view, produce, before, step)


def _run(
    runtime: Runtime, call: CommandCall, view: RuntimeView, produce: Produce, early: Groups, step: str
) -> Committed | Rejected:
    """Обработчик, шаг event и проверки; пустой список изменений без записи и без новой версии."""
    plugin_id, answer = produce(view)
    if isinstance(answer, Block):
        return Rejected(reasons=(answer.reason,))
    changes, result = _outcome(answer)
    changes = _versioned(changes, view.plan, runtime.store.records(view.day.day_id))
    events = () if call.name in (UNDO, REDO) else _event_hooks(view, call, "before:event", changes)
    if isinstance(events, Block):
        return Rejected(reasons=(events.reason,))
    refused = _refused(view, plugin_id, changes)
    if isinstance(refused, Rejected):
        return refused
    if not changes:
        last = max((entry.seq for entry in runtime.store.journal(view.day.day_id)), default=0)
        version = view.plan.version if view.plan else None
        committed = Committed(seq=last, plan_id=call.plan_id, version=version, result=result)
        return _remember(runtime.store, call, view.actor, committed)
    return _apply(runtime, call, view, changes, early + events, result, step, refused)


def _apply(
    runtime: Runtime,
    call: CommandCall,
    view: RuntimeView,
    changes: tuple[Change, ...],
    early: Groups,
    result: dict[str, Any],
    step: str,
    schedule: Evaluation | None,
) -> Committed:
    """Запись команды с хуками before, расписание новой версии и итог на диск, затем хуки after (не у отмены)."""
    store, day_id = runtime.store, view.day.day_id
    reverts = _target(store.journal(day_id), view.actor, call.name, call.plan_id)
    entry = store.apply(
        day_id,
        view.actor,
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
    committed = Committed(seq=entry.seq, plan_id=call.plan_id, version=plan.version if plan else None, result=result)
    _remember(store, call, view.actor, committed)
    if reverts is None:
        after = replace(view, plan=plan, day=replace(view.day, basis=entry.seq))
        _journal_groups(runtime, day_id, _late(call, after, entry, step), entry.seq)
        store.save()
    return committed


def _journal_groups(runtime: Runtime, day_id: str, groups: Groups, cause: int) -> None:
    """Изменения хуков записями журнала от их плагинов с причиной cause."""
    for hook, plugin_id, group in groups:
        runtime.store.apply(day_id, Actor(kind="plugin", id=plugin_id), hook, group, runtime.clock(), cause=cause)


def _late(call: CommandCall, view: RuntimeView, entry: Entry, step: str) -> Groups:
    """Хуки after после записанной команды; сбой плагина идёт в журнал процесса и не отменяет команду."""
    try:
        return _after(call, view, entry, step)
    except Exception:
        LOG.exception("after hooks of %s failed", call.name)
        return ()


def _hooks(view: RuntimeView, hook: str, moment: Moment) -> Block | Groups:
    """run_hooks с именем хука у каждой группы изменений."""
    answer = run_hooks(view, hook, moment)
    if isinstance(answer, Block):
        return answer
    return tuple((hook, plugin_id, changes) for plugin_id, changes in answer if changes)


def _after(call: CommandCall, view: RuntimeView, entry: Entry, step: str) -> Groups:
    """Хуки after:event и after шага (command или import) в виде после записи."""
    events = _event_hooks(view, call, "after:event", entry.changes)
    return events + _hooks(view, f"after:{step}", Moment(f"after:{step}", command=call, plan=view.plan))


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


def _refused(view: RuntimeView, plugin_id: str, changes: tuple[Change, ...]) -> Rejected | Evaluation | None:
    """Факты вне пределов, чужие записи, затем валидатор и checks; у команды с планом без нарушений её оценка."""
    problems = _event_problems(changes) + fact_problems(changes) + _other_plans(changes, view.plan)
    if plugin_id != KERNEL:
        problems += foreign_changes(view.registry, plugin_id, changes, view.store.records(view.day.day_id))
    if problems:
        return Rejected(reasons=problems)
    if view.plan is None or not changes:
        return None
    evaluation = view.evaluate(_new_plan(changes, view.plan).routes, changes)
    return Rejected(violations=evaluation.violations) if evaluation.violations else evaluation


def _other_plans(changes: Sequence[Change], plan: Plan | None) -> tuple[Message, ...]:
    """kernel.plan.other: Put плана, который команда не называет в plan_id."""
    puts = (change.record for change in changes if isinstance(change, Put))
    others = dict.fromkeys(record.id for record in puts if isinstance(record, Plan) and not _is_plan(record, plan))
    return tuple(message(KERNEL, "plan.other", plan=plan_id) for plan_id in others)


def _replay(store: Store, call: CommandCall, actor: Actor) -> Committed | Rejected | None:
    """Прежний итог того же отпечатка по лицу; тот же request_id с другим отпечатком это kernel.request.reused."""
    if store.reply(call.request_id, actor) is None:
        return None
    same = store.reply(f"{call.request_id}:{call.digest()}", actor)
    return same or Rejected(reasons=(message(KERNEL, "request.reused", request_id=call.request_id),))


def _remember(store: Store, call: CommandCall, actor: Actor, committed: Committed) -> Committed:
    """Итог по request_id и по request_id с отпечатком у этого лица, сразу на диск: повтор переживает перезапуск."""
    store.remember(call.request_id, committed, actor)
    store.remember(f"{call.request_id}:{call.digest()}", committed, actor)
    store.save()
    return committed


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


def clock_s(runtime: Runtime, day: Day) -> int:
    """Часы дня в секундах по runtime.clock: прошедший день целиком в прошлом, будущий ещё не начат."""
    now = datetime.fromisoformat(runtime.clock())
    today = now.date().isoformat()
    if today != day.date:
        return 0 if today < day.date else DAY_S - 1
    return now.hour * 3600 + now.minute * 60 + now.second


def _open(runtime: Runtime, actor: Actor, day: Day, plan: Plan | None, at_s: int) -> RuntimeView:
    """Вид команды: состояние дня со слоями плана в секунду at_s, параметры плана или слоя деплойера."""
    params = plan.params if plan else merge_layers((runtime.deployer,))
    return open_view(runtime, actor, state_at(runtime, day.id, at_s, plan_id=plan.id if plan else None), params, plan)


def _outcome(answer: Answer) -> tuple[tuple[Change, ...], dict[str, Any]]:
    """Изменения и итог для клиента из ответа обработчика."""
    if isinstance(answer, Reply):
        return tuple(answer.changes), to_jsonable_python(dict(answer.result))
    return tuple(answer), {}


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
) -> tuple[Change, ...] | Block:
    """undo и redo с хуками цели; undo.nothing, undo.no-move (Ctrl+Z с plan_id), redo.nothing, undo.changed."""
    entries = store.journal(day_id)
    target = _target(entries, actor, REDO if redo else UNDO, plan_id)
    if target is None:
        return Block(_nothing(redo, plan_id))
    group = [entry for entry in entries if target in (entry.seq, entry.cause)]
    if _changed_later(store, entries, group, actor, global_kinds):
        return Block(message(KERNEL, "undo.changed"))
    return tuple(change for entry in reversed(group) for change in entry.undo)


def _nothing(redo: bool, plan_id: str | None) -> Message:
    """Причина, когда отменять или повторять нечего."""
    if redo:
        return message(KERNEL, "redo.nothing")
    return message(KERNEL, "undo.no-move") if plan_id else message(KERNEL, "undo.nothing")


def _target(entries: Sequence[Entry], actor: Actor, action: str, plan_id: str | None = None) -> int | None:
    """Запись, которую отменяет или повторяет action; с plan_id отмена ищет перенос плана; у команды её нет."""
    if action == UNDO:
        return move_target(entries, actor, plan_id) if plan_id else undo_target(entries, actor)
    return redo_target(entries, actor) if action == REDO else None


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
    at = args.get("at")
    if at is not None and not (type(at) is int and 0 <= at < DAY_MIN):
        return Rejected(reasons=(message(KERNEL, "query.at", at=str(at)),))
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


def _query_view(runtime: Runtime, args: Mapping[str, Any], actor: Actor) -> RuntimeView | Rejected:
    """Вид запроса: план из args или выбранный план дня; без дня пустой день и параметры деплойера."""
    day_id, plan_id = args.get("day_id"), args.get("plan_id")
    if day_id is None and plan_id is None:
        return open_view(runtime, actor, EMPTY_DAY, merge_layers((runtime.deployer,)))
    place = _place(runtime.store, day_id, plan_id)
    if isinstance(place, Rejected):
        return place
    day, plan = place
    plans = runtime.store.records(day.id).all(Plan)
    plan = plan or next((item for item in plans if item.status == "selected"), None)
    at = args.get("at")
    return _open(runtime, actor, day, plan, at * 60 if at is not None else clock_s(runtime, day))


def resolve_actor(view: RuntimeView, token: str | None, session_id: str) -> Actor | None:
    """Без токена Actor("session", session_id), с токеном точка actor по правилу first; никто не ответил: None (401)."""
    if not token:
        return Actor(kind="session", id=session_id)
    return first(view.registry, "actor", view.scoped, lambda resolver, scoped: resolver(token, scoped))


def intake(runtime: Runtime, name: str, body: bytes, headers: Mapping[str, str], actor: Actor) -> Committed | Rejected:
    """Тело больше MAX_BODY_BYTES: kernel.body.too-large; обработчик intake, fact_problems, журнал как у команды."""
    if len(body) > MAX_BODY_BYTES:
        return Rejected(reasons=(message(KERNEL, "body.too-large", max_mb=MAX_BODY_BYTES // (1024 * 1024)),))
    today = datetime.fromisoformat(runtime.clock()).date().isoformat()
    runs = [day for day in runtime.store.days() if day.date == today]
    days = [day for day in runs if day.id not in {run.run_of for run in runs}]
    day = next((day for day in days if _has_selected(runtime.store, day)), next(iter(days), None))
    if day is None:
        return Rejected(reasons=(message(KERNEL, "day.missing", day=today),))
    sent = json.dumps([day.id, name, sorted(headers.items())]).encode() + body
    call = CommandCall(name=name, day_id=day.id, request_id=f"intake:{hashlib.sha256(sent).hexdigest()}")
    with _QUEUE:
        return _commit(runtime, call, actor, _handled("intake", name, body, headers))


def _has_selected(store: Store, day: Day) -> bool:
    """В дне есть выбранный план."""
    return any(plan.status == SELECTED for plan in store.records(day.id).all(Plan))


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


class Operations(Protocol):
    """Длинные операции процесса: ход и отмена через вид, изменения в конце одной записью по правилам команды."""

    def start(self, call: CommandCall, actor: Actor) -> Operation:
        """Точка operations call.name в фоне с днём, планом, версией и request_id команды; kernel.operation.unknown."""

    def start_import(self, key: str, files: Mapping[str, bytes], actor: Actor, day_id: str | None) -> Operation:
        """Точка importers с хуками before:import и after:import; без day_id новый день, который не переживёт сбой."""

    def get(self, operation_id: str) -> Operation | None:
        """Состояние операции или None."""

    def cancel(self, operation_id: str) -> Operation | None:
        """Ставит view.cancel операции; итог cancelled без записи изменений."""

    def notifications(self, since: str = "") -> tuple[Notification, ...]:
        """Notification по концу операций после момента since."""


def operations(runtime: Runtime) -> Operations:
    """Исполнитель длинных операций в фоновых потоках, отмена через threading.Event."""
    return _Runner(runtime)


@dataclass(frozen=True)
class _Runner:
    """Операции процесса в памяти: состояния, флаги отмены и уведомления по концу."""

    runtime: Runtime
    states: dict[str, Operation] = field(default_factory=dict)
    cancels: dict[str, threading.Event] = field(default_factory=dict)
    done: list[Notification] = field(default_factory=list)

    def start(self, call: CommandCall, actor: Actor) -> Operation:
        """Операция в фоновом потоке; очередь команд она берёт только на запись итога."""
        return self._launch(call, actor, "operations", (dict(call.args),), "command")

    def start_import(self, key: str, files: Mapping[str, bytes], actor: Actor, day_id: str | None) -> Operation:
        """Импортёр в фоне с хуками before:import и after:import; без day_id сначала пустой день с новым id."""
        created = None
        if day_id is None:
            today = datetime.fromisoformat(self.runtime.clock()).date().isoformat()
            created = Day(id=uuid.uuid4().hex, date=today)
            self._write(created.id, "kernel.day", Put(created))
        call = CommandCall(name=key, day_id=day_id or created.id, request_id=f"import:{uuid.uuid4().hex}")
        return self._launch(call, actor, "importers", (dict(files),), "import", created)

    def _write(self, day_id: str, action: str, change: Change) -> None:
        """Изменение от базы одной записью журнала под очередью команд и сразу на диск."""
        with _QUEUE:
            self.runtime.store.apply(day_id, KERNEL_ACTOR, action, (change,), self.runtime.clock())
            self.runtime.store.save()

    def _launch(
        self, call: CommandCall, actor: Actor, point: str, inputs: tuple, step: str, created: Day | None = None
    ) -> Operation:
        """Состояние, флаг отмены и поток операции."""
        operation = Operation(id=uuid.uuid4().hex, kind=call.name, actor=actor)
        self.states[operation.id] = operation
        self.cancels[operation.id] = threading.Event()
        work = (operation, call, point, inputs, step, created)
        threading.Thread(target=self._work, args=work, daemon=True).start()
        return operation

    def get(self, operation_id: str) -> Operation | None:
        """Состояние операции или None."""
        return self.states.get(operation_id)

    def cancel(self, operation_id: str) -> Operation | None:
        """Ставит флаг отмены; итог cancelled запишет поток операции."""
        if operation_id in self.cancels:
            self.cancels[operation_id].set()
        return self.get(operation_id)

    def notifications(self, since: str = "") -> tuple[Notification, ...]:
        """Уведомления позже момента since."""
        return tuple(note for note in self.done if note.at > since)

    def _work(
        self, operation: Operation, call: CommandCall, point: str, inputs: tuple, step: str, created: Day | None
    ) -> None:
        """Обработчик вне очереди, запись по правилам команды; сбой это failed, созданный под него день удаляется."""
        try:
            answer = self._answer(operation, call, point, inputs)
            ended = self._end(operation, call, answer, step)
        except Exception:
            ended = operation.model_copy(update={"state": "failed", "message": self._failed(call)})
        if created is not None and ended.state != "done":
            self._write(created.id, "kernel.day", Delete(Day, created.id))
        self.states[operation.id] = ended
        self.done.append(Notification(id=uuid.uuid4().hex, at=self.runtime.clock(), message=ended.message))

    def _answer(self, operation: Operation, call: CommandCall, point: str, inputs: tuple) -> tuple[str, Answer]:
        """Ответ обработчика операции с ходом через on_report и отменой через cancel."""
        place = _place(self.runtime.store, call.day_id, call.plan_id)
        if isinstance(place, Rejected):
            return KERNEL, Block(place.reasons[0])
        day, plan = place
        view = _open(self.runtime, operation.actor, day, plan, max((call.at or 0) * 60, clock_s(self.runtime, day)))
        found = view.registry.named(point, call.name)
        if found is None:
            return KERNEL, Block(message(KERNEL, "operation.unknown", name=call.name))
        report = partial(self._report, operation.id)
        scoped = replace(view, cancel=self.cancels[operation.id], on_report=report).scoped(found.plugin_id)
        return found.plugin_id, found.value(*inputs, scoped)

    def _end(self, operation: Operation, call: CommandCall, answer: tuple[str, Answer], step: str) -> Operation:
        """Итог: cancelled без записи, отказ failed с причиной, иначе одна запись журнала и done."""
        if self.cancels[operation.id].is_set():
            return operation.model_copy(update={"state": "cancelled", "message": message(KERNEL, "cancelled")})
        if isinstance(answer[1], Block):
            return operation.model_copy(update={"state": "failed", "message": answer[1].reason})
        with _QUEUE:
            outcome = _commit(self.runtime, call, operation.actor, lambda view: answer, step)
        if not isinstance(outcome, Committed):
            return operation.model_copy(update={"state": "failed", "message": self._failed(call)})
        done = message(KERNEL, "operation.done", kind=call.name)
        return operation.model_copy(
            update={"state": "done", "progress": 1, "message": done, "result": outcome.model_dump_json()}
        )

    def _report(self, operation_id: str, fraction: float, note: Message | None = None) -> None:
        """Ход операции из view.report."""
        self.states[operation_id] = self.states[operation_id].model_copy(update={"progress": fraction, "message": note})

    def _failed(self, call: CommandCall) -> Message:
        """Причина сбоя операции."""
        return message(KERNEL, "operation.failed", kind=call.name)
