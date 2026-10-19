"""Вид исполнения: один на вызов, читает реестр Б2 и хранилище Б3, службы идут в сборку Б4, валидатор Б6 и расчёт Б5."""

from __future__ import annotations

import threading
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, TypeVar

from planner.kernel import KERNEL
from planner.kernel.api import Arrival, Cancel, Line, Outcome, StartPoint
from planner.kernel.changes import Actor, Block, Change
from planner.kernel.evaluation import Evaluation, Explanation
from planner.kernel.messages import Message
from planner.kernel.records import DayState, Engineer, Event, Order, Plan, Point, Route
from planner.kernel.runtime.loader import Registry
from planner.kernel.runtime.store import Store
from planner.kernel.settings import KernelSettings, Layer, VariantParams
from planner.kernel.vocabulary import Instance, Supports, TravelMatrix

R = TypeVar("R")


@dataclass(frozen=True)
class Runtime:
    """Корень исполнения: хранилище, реестр по набору плагинов, слой деплойера и часы ISO для Entry.at и view.now."""

    store: Store
    registry: Callable[[tuple[str, ...]], Registry]
    deployer: Layer
    clock: Callable[[], str]


@dataclass(frozen=True)
class RuntimeView:
    """View одного вызова; settings это настройки plugin_id, scoped даёт вид для вклада другого плагина."""

    registry: Registry
    store: Store
    actor: Actor
    day: DayState
    params: VariantParams
    settings: Mapping[str, Any]
    kernel: KernelSettings
    now: str
    plan: Plan | None = None
    events: tuple[Event, ...] = ()
    replanning: bool = False
    supports: Supports | None = None
    changes: tuple[Change, ...] = ()
    plugin_id: str = KERNEL
    lang: str = "ru"
    cancel: Cancel = field(default_factory=threading.Event)
    on_note: Callable[[Message], None] | None = None
    on_report: Callable[[float, Message | None], None] | None = None

    def scoped(self, plugin_id: str) -> RuntimeView:
        """Тот же вызов с settings плагина plugin_id из loader.plugin_settings; это Scope для loader.first и collect."""
        raise NotImplementedError

    def get(self, kind: type[R], id: str) -> R | None:
        """Запись из store.records(day, plan, basis, changes)."""
        raise NotImplementedError

    def all(self, kind: type[R]) -> Iterable[R]:
        """Записи вида дня и global из store.records(day, plan, basis, changes)."""
        raise NotImplementedError

    def provided(self, capability: str) -> bool:
        """Есть ли включённый поставщик: registry.provider(capability) не None."""
        raise NotImplementedError

    def query(self, capability: str, key: str, args: Mapping[str, Any]) -> Any:
        """Запрос key у первого поставщика способности с таким запросом, в его виде; поставщика нет: None."""
        raise NotImplementedError

    def start_point(self, engineer: Engineer) -> StartPoint | None:
        """Точка start-point по правилу first."""
        raise NotImplementedError

    def duration(self, order: Order) -> int | None:
        """Точка duration по правилу first."""
        raise NotImplementedError

    def travel(
        self, mode: str, points: Sequence[Point], orders: Sequence[str | None] | None = None
    ) -> TravelMatrix | None:
        """travel-time:<mode> по правилу first, плюс сумма arrival:<mode>.expected при i != j и ненулевом расстоянии."""
        raise NotImplementedError

    def path(self, mode: str, points: Sequence[Point]) -> tuple[Line, ...]:
        """Линии отрезков от travel-time:<mode>; где поставщик молчит, прямая."""
        raise NotImplementedError

    def arrival(self, mode: str, point: Point, at: int, seed: int) -> Arrival:
        """Сумма минут arrival:<mode>.sample по порядку конфига, park и tried от первого ответа."""
        raise NotImplementedError

    def instance(self) -> Instance:
        """assembly.assemble без движка: сведённый словарь всех включённых плагинов до свёртки ярусов."""
        raise NotImplementedError

    def evaluate(
        self,
        routes: Mapping[str, Sequence[str]],
        changes: Sequence[Change] = (),
        only: Collection[str] | None = None,
    ) -> Evaluation:
        """assembly.assemble на копии с changes, validator.evaluate против view.day, затем validator.with_plugins."""
        raise NotImplementedError

    def replan(self, events: Sequence[Event], changes: Sequence[Change] = ()) -> Outcome | Block:
        """day.replan: расчёт на копии дня без записи, состояние копии в минуту первого события."""
        raise NotImplementedError

    def explain(self, evaluation: Evaluation) -> tuple[Explanation, ...]:
        """Точка explanations по правилу collect, каждому плагину свой вид."""
        raise NotImplementedError

    def actual(self) -> Mapping[str, Route]:
        """store.actual_routes по фактам дня до view.day.at_s."""
        raise NotImplementedError

    def text(self, message: Message) -> str:
        """Перевод на языке lang по loader.dictionaries; нет ключа: сам ключ."""
        raise NotImplementedError

    def note(self, message: Message) -> None:
        """Заметка в Plan.notes текущего расчёта через on_note; без расчёта не пишется."""
        raise NotImplementedError

    def report(self, fraction: float, message: Message | None = None) -> None:
        """Ход длинной операции через on_report; вне операции не пишется."""
        raise NotImplementedError


def open_view(
    runtime: Runtime, actor: Actor, day: DayState, params: VariantParams, plan: Plan | None = None
) -> RuntimeView:
    """Вид базы: реестр runtime.registry(params.plugins), settings и kernel из loader, now из runtime.clock."""
    raise NotImplementedError
