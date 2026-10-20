"""Вид для тестов плагинов и Б2-Б6: данные вызова в полях, записи списком, службы только переданными функциями."""

from __future__ import annotations

import threading
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, TypeVar

from planner.kernel.api import Arrival, Cancel, Line, Outcome, StartPoint
from planner.kernel.changes import Actor, Block, Change
from planner.kernel.evaluation import Evaluation, Explanation
from planner.kernel.messages import Message
from planner.kernel.records import DayState, Engineer, Event, Order, Plan, Point, Route
from planner.kernel.settings import KernelSettings
from planner.kernel.vocabulary import Instance, Supports, TravelMatrix

R = TypeVar("R")
EMPTY: Mapping[str, Any] = MappingProxyType({})


def empty_day(day_id: str = "day", at: int = 0) -> DayState:
    """Начало дня без заявок и инженеров в минуту at."""
    return DayState(day_id=day_id, at=at, basis=0, pool=(), engineers=EMPTY, at_s=at * 60)


@dataclass(frozen=True)
class FakeView:
    """View в памяти; служба без функции в services падает NotImplementedError с её именем."""

    records: tuple[Any, ...] = ()
    day: DayState = field(default_factory=empty_day)
    plan: Plan | None = None
    settings: Mapping[str, Any] = EMPTY
    kernel: KernelSettings = KernelSettings()
    actor: Actor = Actor(kind="kernel", id="test")
    events: tuple[Event, ...] = ()
    replanning: bool = False
    supports: Supports | None = None
    now: str = "2026-10-19T08:00:00+03:00"
    base_url: str = ""
    cancel: Cancel = field(default_factory=threading.Event)
    services: Mapping[str, Callable[..., Any]] = EMPTY

    def get(self, kind: type[R], id: str) -> R | None:
        return next((record for record in self.all(kind) if record.id == id), None)

    def all(self, kind: type[R]) -> Iterable[R]:
        return tuple(record for record in self.records if isinstance(record, kind))

    def provided(self, capability: str) -> bool:
        return self._serve("provided", capability)

    def query(self, capability: str, key: str, args: Mapping[str, Any], version: int | None = None) -> Any:
        return self._serve("query", capability, key, args)

    def start_point(self, engineer: Engineer) -> StartPoint | None:
        return self._serve("start_point", engineer)

    def duration(self, order: Order) -> int | None:
        return self._serve("duration", order)

    def travel(
        self, mode: str, points: Sequence[Point], orders: Sequence[str | None] | None = None
    ) -> TravelMatrix | None:
        return self._serve("travel", mode, points, orders)

    def path(self, mode: str, points: Sequence[Point]) -> tuple[Line, ...]:
        return self._serve("path", mode, points)

    def arrival(self, mode: str, point: Point, at: int, seed: int) -> Arrival:
        return self._serve("arrival", mode, point, at, seed)

    def instance(self) -> Instance:
        return self._serve("instance")

    def evaluate(
        self,
        routes: Mapping[str, Sequence[str]],
        changes: Sequence[Change] = (),
        only: Collection[str] | None = None,
    ) -> Evaluation:
        return self._serve("evaluate", routes, changes, only)

    def replan(
        self, events: Sequence[Event], changes: Sequence[Change] = (), time_limit_s: int | None = None
    ) -> Outcome | Block:
        return self._serve("replan", events, changes, time_limit_s)

    def explain(self, evaluation: Evaluation) -> tuple[Explanation, ...]:
        return self._serve("explain", evaluation)

    def actual(self) -> Mapping[str, Route]:
        return self._serve("actual")

    def text(self, message: Message) -> str:
        return self._serve("text", message)

    def note(self, message: Message) -> None:
        return self._serve("note", message)

    def report(self, fraction: float, message: Message | None = None) -> None:
        return self._serve("report", fraction, message)

    def _serve(self, name: str, *args: Any) -> Any:
        if name not in self.services:
            raise NotImplementedError(name)
        return self.services[name](*args)
