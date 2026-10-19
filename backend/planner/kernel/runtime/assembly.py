"""Сборка (Б4): узлы и матрицы, вклады constraints, objective и initial, Instance, ярусы и порядок движков."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from planner.kernel.api import Nodes, View
from planner.kernel.messages import Message
from planner.kernel.records import Plan
from planner.kernel.runtime.loader import Registry, Scope
from planner.kernel.settings import KernelSettings
from planner.kernel.terms import Constraint, Objective
from planner.kernel.vocabulary import Instance, Supports


@dataclass(frozen=True)
class Frame:
    """Основа сборки: узлы с матрицами, минуты работы заявок, вид транспорта инженеров и причины отсева."""

    nodes: Nodes
    service_min: Mapping[str, int]
    modes: Mapping[str, str]
    notes: tuple[Message, ...] = ()


@dataclass(frozen=True)
class Terms:
    """Вклады одного плагина в расчёт: ограничения и слагаемые цели в порядке его ответа."""

    plugin_id: str
    constraints: tuple[Constraint, ...] = ()
    objective: tuple[Objective, ...] = ()


@dataclass(frozen=True)
class Assembled:
    """Итог сборки: экземпляр, его узлы и заметки для Plan.notes (отсев, отброшенные вклады и границы)."""

    instance: Instance
    nodes: Nodes
    notes: tuple[Message, ...] = ()


def assemble(registry: Registry, view: View, scope: Scope, engine_id: str | None = None) -> Assembled | Message:
    """Без engine_id это view.instance(); с ним без несовместимых плагинов, отсев по supports, fold_tiers."""
    raise NotImplementedError


def frame(view: View) -> Frame:
    """Узлы через start_point, travel, duration вида; отсев kernel.start.missing, travel.missing, duration.missing."""
    raise NotImplementedError


def contributions(registry: Registry, scope: Scope, nodes: Nodes, excluded: Collection[str] = ()) -> tuple[Terms, ...]:
    """Ответы constraints и objective включённых плагинов, кроме excluded, по порядку конфига, каждому свой вид."""
    raise NotImplementedError


def initial(
    registry: Registry, scope: Scope, nodes: Nodes, base: Plan | None, kernel: KernelSettings
) -> Mapping[str, tuple[str, ...]]:
    """Точка initial по правилу first; никто не ответил: маршруты base, если from_scratch выключен, иначе пусто."""
    raise NotImplementedError


def merge(
    frame: Frame,
    terms: Sequence[Terms],
    initial: Mapping[str, Sequence[str]],
    kernel: KernelSettings,
    supports: Supports | None = None,
    engine_id: str = "",
) -> Assembled:
    """Таблица словаря и merge_soft_bounds; kernel.tier.unknown, engine.dropped, window.empty, first-visit.conflict."""
    raise NotImplementedError


def ranked(instance: Instance) -> Instance:
    """OrderSpec.rank: номер старшего яруса с ценой непостановки заявки, у заявки без цены 0."""
    raise NotImplementedError


def canonical(instance: Instance) -> Instance:
    """Канонический порядок: заявки и маршруты по id, allowed по возрастанию."""
    raise NotImplementedError


def fold_tiers(instance: Instance, engine_id: str, supports: Supports) -> Instance | Message:
    """Один ярус: множитель больше cost_bound ярусов ниже, затем exceeded_limit; переполнение kernel.tier.overflow."""
    raise NotImplementedError


def incompatible(registry: Registry, engine_id: str) -> Mapping[str, Message]:
    """Плагины, выключенные для движка по incompatibility их uses, с причиной."""
    raise NotImplementedError


def engine_order(registry: Registry, kernel: KernelSettings) -> tuple[str, ...]:
    """Правило select: KernelSettings.engine, затем включённые движки по порядку конфига, первыми без incompatible."""
    raise NotImplementedError
