"""Плагин duration-variable: работа по нормативу умножается на коэффициент сложности дома, документы нет."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import asdict, replace
from typing import Any

from pydantic import BaseModel, ValidationError

from planner.kernel import FROZEN
from planner.kernel.api import PluginApi, Query, View, query_spec
from planner.kernel.changes import Block, Change, Delete, Put
from planner.kernel.evaluation import Evaluation, Explanation, Metric
from planner.kernel.manifest import Manifest
from planner.kernel.messages import Message, message
from planner.kernel.records import Order, RecordType
from planner.plugins.duration_variable.model import (
    FACTORS,
    PLUGIN,
    Factors,
    Settings,
    Source,
    coefficient,
    imported,
    minutes,
    synthetic,
)

TEXT = {"type": "string"}
WHOLE = {"type": "integer"}
FLAG = {"type": "boolean"}

Scaled = tuple[Mapping[str, Any], float, tuple[Message, ...]]


class OrderArgs(BaseModel):
    """Аргументы запроса scaled: заявка дня."""

    model_config = FROZEN

    order_id: str


class HouseAnswer(BaseModel):
    """Ответ запроса factors: характеристики дома заявки, их источник и версия модели k."""

    model_config = FROZEN

    factors: Factors | None
    source: Source
    model: str


MANIFEST = Manifest(
    id=PLUGIN,
    version="1.1.0",
    contract="1.1",
    provides=("duration",),
    requires=("normatives",),
    settings=Settings.model_json_schema(),
    fields={
        "order": {
            "skill": TEXT,
            "gigabit": FLAG,
            "address": TEXT,
            "address_normalized": TEXT,
            "floor": WHOLE,
            "elevator": FLAG,
            "entrances": WHOLE,
            "apartments": WHOLE,
            "wiring": TEXT,
        }
    },
    i18n=PLUGIN,
    queries={"scaled": query_spec(OrderArgs, int | None), "factors": query_spec(OrderArgs, HouseAnswer | None)},
)


def register(api: PluginApi) -> None:
    """Вклады плагина."""
    api.add("records", RecordType(f"{PLUGIN}.factors", Factors, plan_fact=True))
    api.add("duration", duration)
    api.add("queries", Query(scaled_minutes, OrderArgs, int | None), key="scaled")
    api.add("queries", Query(house_factors, OrderArgs, HouseAnswer | None), key="factors")
    api.add("commands", set_factors, key="set-factors")
    api.add("explanations", explain)
    api.add("metrics", metrics)


def duration(order: Order, view: View) -> int | None:
    """Минуты по нормативу с k; длительность заявки не по нормативу: None, ответ даёт следующий плагин."""
    found = scaled(order, view)
    if found is None:
        return None
    split, k, _ = found
    return minutes(split, k)


def scaled_minutes(args: Mapping[str, str], view: View) -> int | None:
    """Запрос scaled: минуты заявки дня по нормативу с k; заявки или разложения нет: None."""
    order = view.get(Order, args["order_id"])
    return duration(order, view) if order else None


def house_factors(args: Mapping[str, str], view: View) -> HouseAnswer | None:
    """Запрос factors: характеристики дома заявки дня, источник и версия модели; заявки нет: None."""
    order = view.get(Order, args["order_id"])
    if order is None:
        return None
    factors, source = house(order, view)
    return HouseAnswer(factors=factors, source=source, model=MANIFEST.version)


def house(order: Order, view: View) -> tuple[Factors | None, Source]:
    """Характеристики дома по порядку: ручная запись, поля импорта, синтетика по seed, если включена, иначе нет."""
    manual = view.get(Factors, order.id)
    return (manual, "manual") if manual else unrecorded(order, view)


def unrecorded(order: Order, view: View) -> tuple[Factors | None, Source]:
    """Характеристики дома без ручной записи: поля импорта, синтетика по seed, если включена, иначе нет."""
    given = imported(order)
    if given:
        return given, "import"
    if Settings.model_validate(view.settings).synthesize:
        return synthetic(order, view.kernel.seed), "synthetic"
    return None, "none"


def scaled(order: Order, view: View) -> Scaled | None:
    """Разложение норматива от поставщика normatives, k и строки поправок; без разложения None."""
    split = view.query("normatives", "norm", {"order_id": order.id})
    if split is None:
        return None
    factors, _ = house(order, view)
    return split, *coefficient(order, factors, Settings.model_validate(view.settings))


def set_factors(args: Mapping[str, Any], view: View) -> Sequence[Change] | Block:
    """Правка или снятие ручного дома заявки, stale при новых минутах; отказ без заявки, разложения, у начатой, вне пределов."""
    order_id = str(args.get("order_id", ""))
    order = view.get(Order, order_id)
    if order is None:
        return Block(message(PLUGIN, "unknown-order", order=order_id))
    split = view.query("normatives", "norm", {"order_id": order_id})
    if split is None:
        return Block(message(PLUGIN, "no-split", order=order_id))
    if any(visit.order_id == order_id for state in view.day.engineers.values() for visit in state.done):
        return Block(message(PLUGIN, "started", order=order_id))
    try:
        factors = edited(order, args["factors"], view)
    except (KeyError, TypeError, ValidationError):
        return Block(message(PLUGIN, "bad-factors", order=order_id))
    before = length(order, house(order, view)[0], split, view)
    after = length(order, factors or unrecorded(order, view)[0], split, view)
    marked = view.duration(order) == before and after != before
    return [Put(factors) if factors else Delete(Factors, order_id), *plan_changes(order_id, marked, view)]


def edited(order: Order, sent: Mapping[str, Any] | None, view: View) -> Factors | None:
    """Ручная запись после правки: присланные поля поверх известных; None вместо полей снимает ручную запись."""
    return None if sent is None else FACTORS.validate_python({**known(order, view), **sent, "id": order.id})


def length(order: Order, factors: Factors | None, split: Mapping[str, Any], view: View) -> int:
    """Минуты заявки по нормативу с k от этих характеристик дома."""
    return minutes(split, coefficient(order, factors, Settings.model_validate(view.settings))[0])


def known(order: Order, view: View) -> dict[str, Any]:
    """Известные характеристики дома, поверх которых ложится правка: прежняя ручная запись или поля импорта."""
    found = view.get(Factors, order.id) or imported(order)
    return asdict(found) if found else {}


def plan_changes(order_id: str, marked: bool, view: View) -> list[Change]:
    """Связывает правку с планом для отмены и добавляет заметку при изменении длительности."""
    if view.plan is None:
        return []
    note = message(PLUGIN, "stale", order=order_id)
    plan = view.plan
    if marked and note not in plan.notes:
        plan = replace(plan, notes=(*plan.notes, note))
    return [Put(plan)]


def explain(evaluation: Evaluation, view: View) -> Iterator[Explanation]:
    """Формула длительности и поправки k для заявок плана, чью длительность дал этот плагин."""
    for order, (split, k, reasons) in own(order_ids(evaluation), view):
        total = minutes(split, k)
        whole = int(k) if k.is_integer() else k
        formula = message(PLUGIN, "formula", tech=split["tech_min"], k=whole, docs=split["docs_min"], minutes=total)
        for line in (formula, *reasons):
            yield Explanation(line, order_id=order.id, topic="duration")


def metrics(evaluation: Evaluation, view: View) -> Iterator[Metric]:
    """Заявки со сложным (k больше 1) и простым (k меньше 1) объектом, минуты на них при k=1 и по расписанию валидатора."""
    visits = (visit for route in evaluation.routes.values() for visit in route.visits)
    spans = {visit.order_id: visit.finish - visit.start for visit in visits}
    found = [(order.id, split, k) for order, (split, k, _) in own(spans, view)]
    complex_sites, simple_sites = sum(k > 1 for *_, k in found), sum(k < 1 for *_, k in found)
    yield Metric(f"{PLUGIN}.complex", complex_sites, message(PLUGIN, "metric.complex"), unit="count")
    yield Metric(f"{PLUGIN}.simple", simple_sites, message(PLUGIN, "metric.simple"), unit="count")
    base, work = sum(minutes(split, 1.0) for _, split, _ in found), sum(spans[order_id] for order_id, *_ in found)
    yield Metric(f"{PLUGIN}.base-min", base, message(PLUGIN, "metric.base-min"), unit="min")
    yield Metric(f"{PLUGIN}.work-min", work, message(PLUGIN, "metric.work-min"), unit="min")


def own(wanted: Iterable[str], view: View) -> Iterator[tuple[Order, Scaled]]:
    """Заявки дня из списка, чью длительность дал этот плагин, с разложением норматива, k и поправками."""
    for order_id in wanted:
        order = view.get(Order, order_id)
        found = scaled(order, view) if order else None
        if found and view.duration(order) == minutes(found[0], found[1]):
            yield order, found


def order_ids(evaluation: Evaluation) -> tuple[str, ...]:
    """Заявки плана: поставленные по маршрутам и непоставленные."""
    placed = (visit.order_id for route in evaluation.routes.values() for visit in route.visits)
    return (*placed, *evaluation.unassigned)
