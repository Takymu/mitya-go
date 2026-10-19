"""Команды (Б5b): исполнение по порядку контракта, отмена и повтор по лицу, длинные операции, лицо по токену, intake."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from planner.kernel.changes import Actor, Block, Change, CommandCall, Committed, Conflict
from planner.kernel.editor import Notification, Operation
from planner.kernel.evaluation import Violation
from planner.kernel.messages import Message
from planner.kernel.records import Plan
from planner.kernel.runtime.store import Store
from planner.kernel.runtime.view import Runtime, RuntimeView

MAX_BODY_BYTES = 1024 * 1024


@dataclass(frozen=True)
class Rejected:
    """Отказ 422: причины блоков и нарушения валидатора и checks."""

    reasons: tuple[Message, ...] = ()
    violations: tuple[Violation, ...] = ()


def execute(runtime: Runtime, call: CommandCall, actor: Actor) -> Committed | Conflict | Rejected:
    """reply, conflict, before:command, обработчик, foreign_changes, прошлое и checks, apply, after:command с cause."""
    raise NotImplementedError


def conflict(plan: Plan, expected_version: int | None) -> Conflict | None:
    """409 с kernel.conflict (plan, expected, actual), если expected_version задана и не равна Plan.version."""
    raise NotImplementedError


def reverse(store: Store, day_id: str, actor: Actor, redo: bool = False) -> tuple[Change, ...] | Block:
    """undo и redo: обратные изменения последней команды actor с её хуками; kernel.undo.empty, kernel.undo.changed."""
    raise NotImplementedError


def ask(runtime: Runtime, name: str, args: Mapping[str, Any], actor: Actor) -> Any:
    """Запрос `<plugin-id>.<key>`: день в минуту args["at"], план args["plan_id"] или выбранный; query.unknown."""
    raise NotImplementedError


def resolve_actor(view: RuntimeView, token: str | None, session_id: str) -> Actor | None:
    """Без токена Actor("session", session_id), с токеном точка actor по правилу first; никто не ответил: None (401)."""
    raise NotImplementedError


def intake(runtime: Runtime, name: str, body: bytes, headers: Mapping[str, str], actor: Actor) -> Committed | Rejected:
    """Тело больше MAX_BODY_BYTES: kernel.body.too-large; обработчик intake, fact_problems, журнал как у команды."""
    raise NotImplementedError


def fact_problems(changes: Sequence[Change]) -> tuple[Message, ...]:
    """Факты в Put: широта в [-90, 90], долгота в [-180, 180], at_s в пределах дня, иначе kernel.fact.range."""
    raise NotImplementedError


class Operations(Protocol):
    """Длинные операции процесса: ход и отмена через вид, изменения в конце одной записью по правилам команды."""

    def start(self, name: str, args: Mapping[str, Any], actor: Actor, day_id: str) -> Operation:
        """Точка operations `<plugin-id>.<key>` в фоне; очередь команд не держит; kernel.operation.unknown."""

    def start_import(self, key: str, files: Mapping[str, bytes], actor: Actor, day_id: str | None) -> Operation:
        """Точка importers с хуками before:import и after:import; без day_id база создаёт пустой день с новым id."""

    def get(self, operation_id: str) -> Operation | None:
        """Состояние операции или None."""

    def cancel(self, operation_id: str) -> Operation | None:
        """Ставит view.cancel операции; итог cancelled без записи изменений."""

    def notifications(self, since: str = "") -> tuple[Notification, ...]:
        """Notification по концу операций после момента since."""


def operations(runtime: Runtime) -> Operations:
    """Исполнитель длинных операций в фоновых потоках, отмена через threading.Event."""
    raise NotImplementedError
