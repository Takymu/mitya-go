"""Ручные правки: перенос и снятие заявки новой версией того же плана, закрепление записью дня."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, ValidationError
from pydantic.json_schema import SkipJsonSchema

from planner.kernel import FROZEN
from planner.kernel.api import View
from planner.kernel.changes import Block, Change, Delete, Put
from planner.kernel.evaluation import Evaluation, Violation
from planner.kernel.messages import Message, message
from planner.kernel.records import Engineer, Order

ID = "manual-edit"

Routes = Mapping[str, tuple[str, ...]]


class Settings(BaseModel):
    """Ярус цены закрепления и снятые вручную заявки: заявка и план, в котором её сняли."""

    model_config = FROZEN

    tier: str = "pinned"
    removed: dict[str, str] = {}
    preserve_removed: SkipJsonSchema[bool] = False


@dataclass(frozen=True)
class Pin:
    """Закреплённая заявка дня: id это id заявки."""

    id: str


class OrderArgs(BaseModel):
    """Заявка правки."""

    model_config = FROZEN

    order_id: str = Field(min_length=1)


class MoveArgs(BaseModel):
    """Заявка, инженер и место в его маршруте: номер визита или best для лучшего места."""

    model_config = FROZEN

    order_id: str = Field(min_length=1)
    engineer_id: str = Field(min_length=1)
    position: Annotated[int, Field(ge=0)] | Literal["best"] = "best"


def move(args: Mapping[str, Any], view: View) -> Sequence[Change] | Block:
    """Перенос к инженеру на место или на лучшее место без нарушений по пробегу его маршрута."""
    parsed = _parsed(MoveArgs, args, view)
    if isinstance(parsed, Block):
        return parsed
    refused = blocked(parsed.order_id, parsed.engineer_id, view)
    if refused:
        return Block(refused)
    routes = without(view.plan.routes, parsed.order_id, {donor(view.plan.routes, parsed.order_id, parsed.engineer_id)})
    if parsed.position == "best":
        found = placed(routes, parsed.engineer_id, parsed.order_id, view, view.evaluate(view.plan.routes))
        if isinstance(found, Message):
            return Block(found)
        routes = found[0]
    elif parsed.position < frozen(view, parsed.engineer_id):
        return Block(message(ID, "move.before-frozen"))
    else:
        routes = inserted(routes, parsed.engineer_id, parsed.order_id, parsed.position)
    if routes == _plain(view.plan.routes):
        return []
    removed = {key: value for key, value in _settings(view).removed.items() if key != parsed.order_id}
    return [_put(view, routes, removed)]


def unassign(args: Mapping[str, Any], view: View) -> Sequence[Change] | Block:
    """Снятие заявки с маршрута; закреплённую сначала открепляют."""
    parsed = _parsed(OrderArgs, args, view)
    if isinstance(parsed, Block):
        return parsed
    if view.get(Pin, parsed.order_id):
        return Block(message(ID, "unassign.pinned", order=parsed.order_id))
    refused = blocked(parsed.order_id, None, view)
    if refused:
        return Block(refused)
    routes = without(view.plan.routes, parsed.order_id)
    if routes == _plain(view.plan.routes):
        return []
    return [_put(view, routes, {**_settings(view).removed, parsed.order_id: view.plan.id})]


def pin(args: Mapping[str, Any], view: View) -> Sequence[Change] | Block:
    """Закрепление заявки в дне без плана: каждый следующий расчёт дня ставит её прежде всех остальных."""
    parsed = _read(OrderArgs, args)
    if isinstance(parsed, Block):
        return parsed
    if view.get(Order, parsed.order_id) is None:
        return Block(message(ID, "order.unknown", order=parsed.order_id))
    return [] if view.get(Pin, parsed.order_id) else [Put(Pin(parsed.order_id))]


def unpin(args: Mapping[str, Any], view: View) -> Sequence[Change] | Block:
    """Снятие закрепления в дне."""
    parsed = _read(OrderArgs, args)
    if isinstance(parsed, Block):
        return parsed
    return [Delete(Pin, parsed.order_id)] if view.get(Pin, parsed.order_id) else []


def _parsed(model: type[BaseModel], args: Mapping[str, Any], view: View) -> Any:
    """Аргументы по модели для открытого плана; иначе блок с причиной."""
    if view.plan is None:
        return Block(message(ID, "no-plan"))
    return _read(model, args)


def _read(model: type[BaseModel], args: Mapping[str, Any]) -> Any:
    """Аргументы по модели; иначе блок с тем, что нужно этой правке."""
    try:
        return model.model_validate(args)
    except ValidationError:
        return Block(message(ID, "args" if model is MoveArgs else "args.order"))


def blocked(order_id: str, engineer_id: str | None, view: View) -> Message | None:
    """Почему заявку нельзя трогать или ставить инженеру: нет её или инженера, визит начат, инженер недоступен."""
    if view.get(Order, order_id) is None:
        return message(ID, "order.unknown", order=order_id)
    engineer = view.get(Engineer, engineer_id) if engineer_id else None
    if engineer_id and engineer is None:
        return message(ID, "move.unknown-engineer", engineer=engineer_id)
    if any(visit.order_id == order_id for state in view.day.engineers.values() for visit in state.done):
        return message(ID, "move.frozen", order=order_id)
    state = view.day.engineers.get(engineer_id) if engineer_id else None
    if engineer and state and state.closed:
        return message(ID, "move.closed", engineer=engineer.name)
    return None


def placed(
    routes: Routes, engineer_id: str, order_id: str, view: View, before: Evaluation
) -> tuple[Routes, Evaluation] | Message:
    """Место без новых против before нарушений с самым коротким маршрутом."""
    current = routes.get(engineer_id, ())
    first = min(frozen(view, engineer_id), len(current))
    tried = [
        (option, view.evaluate(option))
        for option in (inserted(routes, engineer_id, order_id, position) for position in range(first, len(current) + 1))
    ]
    fits = [item for item in tried if not added(item[1], before)]
    if fits:
        return min(fits, key=lambda item: item[1].routes[engineer_id].distance_m)
    return _reason(added(tried[-1][1], before), engineer_id, order_id, view)


def added(evaluation: Evaluation, before: Evaluation) -> tuple[Violation, ...]:
    """Нарушения, которых не было в оценке плана до правки."""
    return tuple(item for item in evaluation.violations if item not in before.violations)


def _reason(violations: Sequence[Violation], engineer_id: str, order_id: str, view: View) -> Message:
    """Первое новое нарушение с этой заявкой или инженером, иначе "не помещается"."""
    own = (item for item in violations if order_id == item.order_id or engineer_id == item.engineer_id)
    found = next(own, None)
    if found:
        return found.message
    return message(ID, "move.no-room", order=order_id, engineer=view.get(Engineer, engineer_id).name)


def frozen(view: View, engineer_id: str) -> int:
    """Число начатых и выполненных визитов в начале маршрута инженера."""
    state = view.day.engineers.get(engineer_id)
    return len(state.done) if state else 0


def donor(routes: Routes, order_id: str, engineer_id: str) -> str | None:
    """Чья бригада уходит к инженеру: он сам, если заявка уже у него, иначе первый, у кого она стоит."""
    holders = [holder for holder, ids in routes.items() if order_id in ids]
    return engineer_id if engineer_id in holders else next(iter(holders), None)


def without(routes: Routes, order_id: str, engineers: Collection[str] | None = None) -> dict[str, tuple[str, ...]]:
    """Маршруты без заявки у инженеров engineers, без них у всех."""
    taken = routes.keys() if engineers is None else engineers
    return {
        engineer_id: tuple(item for item in ids if item != order_id) if engineer_id in taken else tuple(ids)
        for engineer_id, ids in routes.items()
    }


def inserted(routes: Routes, engineer_id: str, order_id: str, position: int) -> dict[str, tuple[str, ...]]:
    """Маршруты с заявкой на месте position у инженера; место за концом это конец маршрута."""
    current = routes.get(engineer_id, ())
    return {**routes, engineer_id: (*current[:position], order_id, *current[position:])}


def _plain(routes: Routes) -> dict[str, tuple[str, ...]]:
    return {engineer_id: tuple(ids) for engineer_id, ids in routes.items()}


def _settings(view: View) -> Settings:
    return Settings.model_validate(view.settings)


def _put(view: View, routes: Routes, removed: dict[str, str]) -> Put:
    """Новая версия плана: порядок заявок и снятые вручную заявки в параметрах плана."""
    plan = view.plan
    settings = {**plan.params.settings, ID: {**plan.params.settings.get(ID, {}), "removed": removed}}
    params = plan.params.model_copy(update={"settings": settings})
    return Put(replace(plan, routes=routes, params=params, origin="manual"))
