"""Расчёт дня (Б5a): события, состояние дня, хуки шагов, стратегия и попытки, движок, запись, выбор и варианты плана."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from planner.kernel.api import Attempt, Cancel, Moment, Outcome, Progress
from planner.kernel.changes import Actor, Block, Change, Entry
from planner.kernel.messages import Message
from planner.kernel.records import DayState, Event, Plan
from planner.kernel.runtime.assembly import Assembled
from planner.kernel.runtime.view import Runtime, RuntimeView
from planner.kernel.settings import Layer, VariantParams
from planner.kernel.vocabulary import Solution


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


@dataclass(frozen=True)
class Solved:
    """Ответ движка, прошедший validator.admit: сборка под движок, решение, id движка и заметки переходов."""

    assembled: Assembled
    solution: Solution
    engine_id: str
    notes: tuple[Message, ...] = ()


def state_at(runtime: Runtime, day_id: str, at_s: int) -> DayState:
    """store.day_state по фактам и расписанию выбранного плана (кэш или валидатор), затем apply_events до at_s."""
    raise NotImplementedError


def apply_events(state: DayState, events: Sequence[Event]) -> DayState:
    """Пять видов базы до state.at: заявки входят и выходят из pool, unavailable закрывает, delayed сдвигает free_at."""
    raise NotImplementedError


def take_events(view: RuntimeView, events: Sequence[Event]) -> Entry | Block:
    """Шаг event: before:event, Put событий одной записью журнала, after:event с cause; изменения хуков до сборки."""
    raise NotImplementedError


def pull_facts(view: RuntimeView, since_s: int, until_s: int) -> Entry | None:
    """Часы дня: field-sources по порядку конфига за [since_s, until_s), факты записью от kernel; нет фактов: None."""
    raise NotImplementedError


def run_hooks(view: RuntimeView, hook: str, moment: Moment) -> Block | tuple[tuple[str, tuple[Change, ...]], ...]:
    """Хуки по порядку конфига: before отдаёт первый Block; Block из after это RuntimeError(kernel.hook.after-block)."""
    raise NotImplementedError


def solve(view: RuntimeView, progress: Progress | None = None) -> Solved | Block:
    """По engine_order: assemble, solve, admit; заметки engine.fallback, failed; Block engine.none, tier.overflow."""
    raise NotImplementedError


def make_attempt(view: RuntimeView, deadline: float) -> Attempt:
    """Attempt: changes на копии, initial, бюджет до deadline, хуки before:*, после отмены Block(kernel.cancelled)."""
    raise NotImplementedError


def run_strategy(view: RuntimeView, attempt: Attempt) -> Outcome | Block:
    """Точка strategy: первый ответ не None по порядку конфига; без стратегий одна попытка со всем бюджетом."""
    raise NotImplementedError


def compute(runtime: Runtime, request: PlanRequest, cancel: Cancel | None = None) -> Outcome | Block:
    """Расчёт без записи: take_events, state_at, вид с events и replanning, run_strategy, оценка с with_plugins."""
    raise NotImplementedError


def commit(runtime: Runtime, request: PlanRequest, outcome: Outcome) -> Plan | Block:
    """Шаг commit: before:commit, новый план (id, parent_id, group_id, events, notes, basis), слой и кэш оценки."""
    raise NotImplementedError


def select(runtime: Runtime, actor: Actor, plan_id: str) -> Entry | Block:
    """Шаг select: before:select, статус selected, слой плана в день одной записью; нет плана kernel.plan.missing."""
    raise NotImplementedError


def params_for(runtime: Runtime, layers: Sequence[Layer]) -> VariantParams | Block:
    """merge_layers слоёв default, deployer и layers с locked_keys, затем check_params; отказ первой причиной."""
    raise NotImplementedError


def variants(runtime: Runtime, request: PlanRequest, params: Sequence[VariantParams]) -> tuple[Plan, ...] | Block:
    """Варианты одного расчёта с общим group_id; каждый VariantParams сначала проходит loader.check_params."""
    raise NotImplementedError


def replan(view: RuntimeView, events: Sequence[Event], changes: Sequence[Change] = ()) -> Outcome | Block:
    """view.replan для П39: compute на копии дня с changes, состояние копии в минуту первого события, без записи."""
    raise NotImplementedError

