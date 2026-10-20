"""Изменения, журнал "кто что изменил" и команды с версией плана."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from pydantic import BaseModel, Field, model_validator

from planner.kernel import FROZEN, KERNEL
from planner.kernel.messages import Message
from planner.kernel.records import Event, Plan, StatusFact
from planner.kernel.vocabulary import DAY_MIN

UNDO = "kernel.undo"
REDO = "kernel.redo"


@dataclass(frozen=True)
class Actor:
    """Кто действует: device или session до авторизации, plugin или kernel; subject это инженер устройства."""

    kind: str
    id: str
    subject: str | None = None


class Record(Protocol):
    """Запись хранилища: ключ это вид записи и id сущности."""

    @property
    def id(self) -> str: ...


@dataclass(frozen=True)
class Put:
    """Создать или заменить запись."""

    record: Record


@dataclass(frozen=True)
class Delete:
    """Удалить запись класса kind с этим id."""

    kind: type
    id: str


Change = Put | Delete


@dataclass(frozen=True)
class Block:
    """Блокирующий ответ с причиной: шаг или команда не выполняются."""

    reason: Message


@dataclass(frozen=True)
class Reply:
    """Ответ команды с данными для клиента: изменения и JSON итога в Committed.result; secret не идёт в кэш повторов."""

    changes: tuple[Change, ...] = ()
    result: Mapping[str, Any] = field(default_factory=dict)
    secret: bool = False


@dataclass(frozen=True)
class Entry:
    """Запись журнала дня: кто, действие, изменения и обратные им, причина, ключ и отпечаток повтора, что отменяет."""

    seq: int
    day_id: str
    actor: Actor
    action: str
    changes: tuple[Change, ...]
    undo: tuple[Change, ...]
    at: str
    cause: int | None = None
    request_id: str | None = None
    digest: str | None = None
    reverts: int | None = None
    layers: Mapping[str, tuple[Change, ...]] = field(default_factory=dict)


def _commands(entries: Sequence[Entry], actor: Actor) -> list[Entry]:
    """Записи команд этого actor по порядку журнала, без записей хуков."""
    return [entry for entry in entries if entry.actor == actor and entry.cause is None]


def undo_target(entries: Sequence[Entry], actor: Actor) -> int | None:
    """Номер последней обычной команды actor, которая не отменена: повтор снимает отмену."""
    own = _commands(entries, actor)
    by_seq = {entry.seq: entry for entry in own}
    undone: set[int | None] = set()
    for entry in own:
        if entry.action == UNDO:
            undone.add(entry.reverts)
        elif entry.action == REDO and entry.reverts in by_seq:
            undone.discard(by_seq[entry.reverts].reverts)
    plain = [entry.seq for entry in own if entry.action not in (UNDO, REDO)]
    return next((seq for seq in reversed(plain) if seq not in undone), None)


def move_target(
    entries: Sequence[Entry], actor: Actor, plan_id: str, plan_facts: Collection[type] = ()
) -> int | None:
    """Ctrl+Z редактора: последняя правка или принятие plan_id этим actor после факта, события или ветки."""
    start = max((entry.seq for entry in entries if _crosses(entry, plan_id)), default=0)
    later = (entry for entry in entries if entry.seq > start)
    moved = undo_target(
        [entry for entry in later if entry.action in (UNDO, REDO) or _moves(entry, plan_id, plan_facts)], actor
    )
    target = undo_target(entries, actor)
    chosen = next((entry for entry in entries if entry.seq == target), None)
    if chosen is not None and chosen.action == "kernel.select":
        accepts = any(
            isinstance(change, Put) and isinstance(change.record, Plan)
            and change.record.id == plan_id and change.record.status == "selected"
            for change in chosen.changes
        )
        if accepts and chosen.seq >= start:
            return chosen.seq
    return moved


def _crosses(entry: Entry, plan_id: str) -> bool:
    """Граница Ctrl+Z: факт статуса, событие или другой план (новый расчёт, выбор и правка другой ветки)."""
    return any(_kind(change) in (Event, StatusFact) or _other_plan(change, plan_id) for change in entry.changes)


def _moves(entry: Entry, plan_id: str, plan_facts: Collection[type]) -> bool:
    """Ручная правка плана plan_id и объявленных плагином фактов; расчёт и выбор базы не правка."""
    if entry.action.startswith(f"{KERNEL}.") or not entry.changes:
        return False
    touches_plan = any(_kind(change) is Plan and _id(change) == plan_id for change in entry.changes)
    return touches_plan and all(
        (_kind(change) is Plan and _id(change) == plan_id) or _kind(change) in plan_facts for change in entry.changes
    )


def _other_plan(change: Change, plan_id: str) -> bool:
    return _kind(change) is Plan and _id(change) != plan_id


def _kind(change: Change) -> type:
    return type(change.record) if isinstance(change, Put) else change.kind


def _id(change: Change) -> str:
    return change.record.id if isinstance(change, Put) else change.id


def redo_target(entries: Sequence[Entry], actor: Actor) -> int | None:
    """Номер последней неповторённой записи отмены actor после его последней обычной команды."""
    own = _commands(entries, actor)
    redone = {entry.reverts for entry in own if entry.action == REDO}
    last = max((entry.seq for entry in own if entry.action not in (UNDO, REDO)), default=0)
    undos = [entry.seq for entry in own if entry.action == UNDO and entry.seq > last]
    return next((seq for seq in reversed(undos) if seq not in redone), None)


class CommandCall(BaseModel):
    """Команда клиента: день, план, минута курсора; сервер применяет команды по одной, по порядку прихода."""

    model_config = FROZEN

    name: str
    args: dict[str, Any] = {}
    day_id: str | None = None
    plan_id: str | None = None
    expected_version: int | None = None
    at: int | None = Field(default=None, ge=0, lt=DAY_MIN)
    request_id: str = Field(min_length=1, max_length=120)

    @model_validator(mode="after")
    def _version_with_plan(self) -> CommandCall:
        if self.plan_id is not None and self.expected_version is None:
            raise ValueError("expected_version is required with plan_id")
        return self

    def digest(self) -> str:
        """Отпечаток команды без request_id: тот же request_id с другим отпечатком это отказ, а не повтор."""
        body = json.dumps(self.model_dump(mode="json", exclude={"request_id"}), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(body.encode()).hexdigest()


class Committed(BaseModel):
    """Команда применена: номер записи журнала дня day_id, новая версия плана и итог обработчика."""

    model_config = FROZEN

    seq: int
    day_id: str | None = None
    plan_id: str | None = None
    version: int | None = None
    result: dict[str, Any] = {}


class Conflict(BaseModel):
    """Тело ответа 409: план изменился после версии, от которой считал клиент."""

    model_config = FROZEN

    plan_id: str
    expected: int
    actual: int
    reason: Message
