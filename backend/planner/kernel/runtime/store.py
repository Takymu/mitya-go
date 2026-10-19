"""Хранилище (Б3): записи дня по (вид, id) и записи global, журнал, слой плана, два расписания, состояние дня, диск."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from types import MappingProxyType
from typing import Any, Protocol, TypeVar

from planner.kernel.changes import Actor, Change, Committed, Entry
from planner.kernel.evaluation import Evaluation
from planner.kernel.records import Day, DayState, Migration, RecordType, Route

R = TypeVar("R")

BASE_MIGRATIONS: Mapping[str, Mapping[int, Migration]] = MappingProxyType({})


class Records(Protocol):
    """Записи только для чтения: дня, global и слоёв плана с его предками; ключ это вид записи и id."""

    def get(self, kind: type[R], id: str) -> R | None: ...

    def all(self, kind: type[R]) -> Iterable[R]: ...


class Store(Protocol):
    """Все дни и записи global; меняет записи только apply, одной записью журнала дня на вызов."""

    def days(self) -> tuple[Day, ...]:
        """Дни по дате; день создаёт apply с Put(Day) под новым day_id."""

    def records(
        self, day_id: str, plan_id: str | None = None, basis: int | None = None, changes: Sequence[Change] = ()
    ) -> Records:
        """Записи дня на запись журнала basis (None последняя), слои плана и предков, черновые changes поверх."""

    def journal(self, day_id: str, since: int = 0) -> tuple[Entry, ...]:
        """Записи журнала дня с seq больше since по возрастанию."""

    def apply(
        self,
        day_id: str,
        actor: Actor,
        action: str,
        changes: Sequence[Change],
        at: str,
        cause: int | None = None,
        request_id: str | None = None,
    ) -> Entry:
        """Изменения разом с undo_of; запись global в общее хранилище, Entry в журнал этого дня; kernel.store.kind."""

    def reply(self, request_id: str) -> Committed | None:
        """Прежний итог команды с этим ключом повтора; переживает перезапуск."""

    def remember(self, request_id: str, committed: Committed) -> None:
        """Запомнить итог команды для повтора request_id."""

    def layer(self, plan_id: str) -> tuple[Change, ...]:
        """Слой плана: черновые изменения Outcome.changes, видные плану и его потомкам."""

    def set_layer(self, plan_id: str, changes: Sequence[Change]) -> None:
        """Записать или очистить слой плана; при выборе плана Б5 переносит слой в день через apply."""

    def cached(self, plan_id: str, version: int) -> Evaluation | None:
        """Плановое расписание пары (план, версия) из кэша; дать новое может только валидатор."""

    def cache(self, plan_id: str, version: int, evaluation: Evaluation) -> None:
        """Положить оценку валидатора для пары (план, версия)."""

    def save(self) -> None:
        """Записать изменённые дни на диск с SCHEMA_VERSION и версиями видов."""


def open_store(root: Path, record_types: Sequence[RecordType]) -> Store:
    """Хранилище из папки root с migrate; файл новее базы kernel.store.version, вид без типа хранится сырым."""
    raise NotImplementedError


def migrate(data: Mapping[str, Any], version: int, target: int, migrations: Mapping[int, Migration]) -> dict[str, Any]:
    """Запись с версии version до target по шагам n -> n+1; нет шага: ValueError(kernel.store.migration) (version)."""
    raise NotImplementedError


def kind_of(record: object, record_types: Sequence[RecordType]) -> str:
    """Вид записи по классу: RECORD_KINDS, затем RecordType плагинов; иначе ValueError(kernel.store.kind)."""
    raise NotImplementedError


def undo_of(records: Records, changes: Sequence[Change]) -> tuple[Change, ...]:
    """Обратные изменения по записям до применения: прежняя запись Put, новой записи Delete, в обратном порядке."""
    raise NotImplementedError


def actual_routes(records: Records, until_s: int) -> Mapping[str, Route]:
    """Фактическое расписание из StatusFact и PositionFact дня до секунды until_s, той же формы, что плановое."""
    raise NotImplementedError


def day_state(records: Records, planned: Mapping[str, Route], at_s: int, basis: int) -> DayState:
    """Состояние по визитам в at_s: факты, иначе planned, заморозка и положение по contracts.md; pool без заморозки."""
    raise NotImplementedError
