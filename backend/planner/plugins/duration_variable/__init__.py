"""Плагин duration-variable: работа по нормативу умножается на коэффициент сложности дома, документы нет."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence
from typing import Any

from pydantic import BaseModel, TypeAdapter, ValidationError

from planner.kernel import FROZEN
from planner.kernel.api import PluginApi, Query, View, query_spec
from planner.kernel.changes import Block, Change, Put
from planner.kernel.evaluation import Evaluation, Explanation, Metric
from planner.kernel.manifest import Manifest
from planner.kernel.messages import Message, message
from planner.kernel.records import Order, RecordType
from planner.plugins.duration_variable.model import (
    PLUGIN,
    Factors,
    Settings,
    coefficient,
    minutes,
    synthetic,
)

TEXT = {"type": "string"}

Scaled = tuple[Mapping[str, Any], float, tuple[Message, ...]]


class OrderArgs(BaseModel):
    """Аргументы запроса scaled: заявка дня."""

    model_config = FROZEN

    order_id: str


MANIFEST = Manifest(
    id=PLUGIN,
    version="1.0.0",
    contract="1.1",
    provides=("duration",),
    requires=("normatives",),
    settings=Settings.model_json_schema(),
    fields={
        "order": {"skill": TEXT, "gigabit": {"type": "boolean"}, "address": TEXT, "address_normalized": TEXT}
    },
    i18n=PLUGIN,
    queries={"scaled": query_spec(OrderArgs, int | None)},
)


def register(api: PluginApi) -> None:
    """Вклады плагина."""
    api.add("records", RecordType(f"{PLUGIN}.factors", Factors))
    api.add("duration", duration)
    api.add("queries", Query(scaled_minutes, OrderArgs, int | None), key="scaled")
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


def scaled(order: Order, view: View) -> Scaled | None:
    """Разложение норматива от поставщика normatives, k и строки поправок; без разложения None."""
    split = view.query("normatives", "norm", {"order_id": order.id})
    if split is None:
        return None
    settings = Settings.model_validate(view.settings)
    factors = view.get(Factors, order.id) or (synthetic(order, view.kernel.seed) if settings.synthesize else None)
    return split, *coefficient(order, factors, settings)


def set_factors(args: Mapping[str, Any], view: View) -> Sequence[Change] | Block:
    """Ручные характеристики дома заявки; без заявки, разложения норматива, у начатой работы и вне пределов отказ."""
    order_id = str(args.get("order_id", ""))
    if view.get(Order, order_id) is None:
        return Block(message(PLUGIN, "unknown-order", order=order_id))
    if view.query("normatives", "norm", {"order_id": order_id}) is None:
        return Block(message(PLUGIN, "no-split", order=order_id))
    if any(visit.order_id == order_id for state in view.day.engineers.values() for visit in state.done):
        return Block(message(PLUGIN, "started", order=order_id))
    try:
        factors = TypeAdapter(Factors).validate_python({**args["factors"], "id": order_id})
    except (KeyError, TypeError, ValidationError):
        return Block(message(PLUGIN, "bad-factors", order=order_id))
    return [Put(factors)]


def explain(evaluation: Evaluation, view: View) -> Iterator[Explanation]:
    """Формула длительности и поправки k для заявок плана, чью длительность дал этот плагин."""
    for order, (split, k, reasons) in own(order_ids(evaluation), view):
        total = minutes(split, k)
        whole = int(k) if k.is_integer() else k
        formula = message(PLUGIN, "formula", tech=split["tech_min"], k=whole, docs=split["docs_min"], minutes=total)
        for line in (formula, *reasons):
            yield Explanation(line, order_id=order.id, topic="duration")


def metrics(evaluation: Evaluation, view: View) -> Iterator[Metric]:
    """Поставленные заявки со сложным (k больше 1) и простым (k меньше 1) объектом."""
    placed = (visit.order_id for route in evaluation.routes.values() for visit in route.visits)
    coefficients = [k for _, (_, k, _) in own(placed, view)]
    complex_sites, simple_sites = sum(k > 1 for k in coefficients), sum(k < 1 for k in coefficients)
    yield Metric(f"{PLUGIN}.complex", complex_sites, message(PLUGIN, "metric.complex"), unit="count")
    yield Metric(f"{PLUGIN}.simple", simple_sites, message(PLUGIN, "metric.simple"), unit="count")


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
