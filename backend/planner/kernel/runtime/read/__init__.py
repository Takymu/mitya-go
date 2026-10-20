"""Запросы чтения ядра kernel.<имя> для /api/queries/{name}: модель аргументов, модель ответа и обработчик."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from pydantic import BaseModel

from planner.kernel.changes import Actor
from planner.kernel.runtime.commands import Rejected
from planner.kernel.runtime.read import card, compare, day, field, paths, plan, settings, tree
from planner.kernel.runtime.view import Runtime
from planner.kernel.views import (
    CardArgs,
    CardView,
    CompareArgs,
    CompareView,
    DayArgs,
    DayView,
    FieldArgs,
    FieldView,
    NoArgs,
    PathsArgs,
    PathsView,
    PlanArgs,
    PlanTree,
    PlanView,
    SettingsView,
)


@dataclass(frozen=True)
class ReadQuery:
    """Запрос чтения: модель аргументов, модель ответа и обработчик (runtime, actor, args) -> ответ или Rejected."""

    args: type[BaseModel]
    result: type[BaseModel]
    handler: Callable[[Runtime, Actor, Any], BaseModel | Rejected]


QUERIES: Mapping[str, ReadQuery] = MappingProxyType({
    "kernel.plan": ReadQuery(PlanArgs, PlanView, plan.read),
    "kernel.day": ReadQuery(DayArgs, DayView, day.read),
    "kernel.field": ReadQuery(FieldArgs, FieldView, field.read),
    "kernel.tree": ReadQuery(NoArgs, PlanTree, tree.read),
    "kernel.compare": ReadQuery(CompareArgs, CompareView, compare.read),
    "kernel.paths": ReadQuery(PathsArgs, PathsView, paths.read),
    "kernel.card": ReadQuery(CardArgs, CardView, card.read),
    "kernel.settings": ReadQuery(NoArgs, SettingsView, settings.read),
})


def answer(runtime: Runtime, actor: Actor, name: str, args: Mapping[str, Any]) -> BaseModel | Rejected:
    """Ответ запроса name из QUERIES: аргументы проверяет его модель (ValidationError это 422), затем обработчик."""
    query = QUERIES[name]
    return query.handler(runtime, actor, query.args.model_validate(args))
