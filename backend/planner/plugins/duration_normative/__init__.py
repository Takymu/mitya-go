"""Плагин duration-normative: длительность работы из данных заявки, без неё по нормативу типа работ."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from functools import partial

from pydantic import BaseModel, Field

from planner.kernel import FROZEN
from planner.kernel.api import PluginApi, Query, View, query_spec
from planner.kernel.evaluation import Evaluation, Explanation
from planner.kernel.manifest import Manifest
from planner.kernel.messages import message
from planner.kernel.records import Order
from planner.kernel.settings import DEPLOYER_ONLY
from planner.plugins.duration_normative.normatives import (
    Rule,
    first_match,
    load_rules,
    work_types,
)

PLUGIN = "duration-normative"
TEXT = {"type": "string"}


class Settings(BaseModel):
    """Справочник нормативов в папке данных (только деплойер)."""

    model_config = FROZEN

    normatives: str = Field(default="config/normatives.csv", json_schema_extra=DEPLOYER_ONLY)


class NormArgs(BaseModel):
    """Аргументы запроса norm: заявка дня."""

    model_config = FROZEN

    order_id: str


class Split(BaseModel):
    """Норматив, из которого взята длительность заявки: минуты работ и документов."""

    model_config = FROZEN

    name: str
    tech_min: int
    docs_min: int


MANIFEST = Manifest(
    id=PLUGIN,
    version="1.0.0",
    contract="1.1",
    provides=("duration", "normatives"),
    settings=Settings.model_json_schema(),
    fields={"order": {"duration_min": {"type": "integer"}, "work_type": TEXT, "hd_type": TEXT}},
    i18n=PLUGIN,
    queries={"norm": query_spec(NormArgs, Split | None)},
)


def register(api: PluginApi) -> None:
    """Загружает справочник из папки данных и регистрирует длительность, запросы и объяснения."""
    rules = load_rules(api.data_dir / Settings.model_validate(api.settings).normatives)
    api.add("duration", partial(duration, rules))
    api.add("queries", Query(partial(norm, rules), NormArgs, Split | None), key="norm")
    api.add("queries", lambda args, view: work_types(rules), key="work-types")
    api.add("explanations", partial(explain, rules))


def duration(rules: Sequence[Rule], order: Order, view: View) -> int | None:
    """Минуты из поля duration_min, без него норматив первого подходящего правила; правила нет: None."""
    given = order.fields.get("duration_min")
    if type(given) is int and given > 0:
        return given
    rule = matched(rules, order)
    return rule.norm.total if rule else None


def matched(rules: Sequence[Rule], order: Order) -> Rule | None:
    """Правило справочника по типу работ и типу заявки HD."""
    return first_match(rules, text(order, "work_type"), text(order, "hd_type"))


def text(order: Order, name: str) -> str:
    """Текстовое поле заявки; значение другого типа считается пустым."""
    value = order.fields.get(name)
    return value if isinstance(value, str) else ""


def split_of(rules: Sequence[Rule], order: Order, view: View) -> Split | None:
    """Разложение норматива, если длительность заявки равна нормативу; иначе None."""
    rule = matched(rules, order)
    if rule is None or duration(rules, order, view) != rule.norm.total:
        return None
    return Split(name=rule.norm.name, tech_min=rule.norm.tech_min, docs_min=rule.norm.docs_min)


def norm(rules: Sequence[Rule], args: Mapping[str, str], view: View) -> Split | None:
    """Запрос norm: разложение норматива заявки дня с типом работ; заявки или типа работ нет: None."""
    order = view.get(Order, args["order_id"])
    return split_of(rules, order, view) if order and text(order, "work_type") else None


def explain(rules: Sequence[Rule], evaluation: Evaluation, view: View) -> Iterator[Explanation]:
    """Строка о нормативе или о данных заявки для заявок плана, чью длительность дал этот плагин."""
    for order_id in order_ids(evaluation):
        order = view.get(Order, order_id)
        minutes = duration(rules, order, view) if order else None
        if minutes is None or view.duration(order) != minutes or scaled(order_id, view) == minutes:
            continue
        split = split_of(rules, order, view)
        line = (
            message(PLUGIN, "normative", name=split.name, tech=split.tech_min, docs=split.docs_min)
            if split
            else message(PLUGIN, "from-data", minutes=minutes)
        )
        yield Explanation(line, order_id=order_id, topic="duration")


def scaled(order_id: str, view: View) -> int | None:
    """Минуты заявки от поставщика duration, который умножает норматив на k; те же минуты объясняет он."""
    return view.query("duration", "scaled", {"order_id": order_id})


def order_ids(evaluation: Evaluation) -> tuple[str, ...]:
    """Заявки плана: поставленные по маршрутам и непоставленные."""
    placed = (visit.order_id for route in evaluation.routes.values() for visit in route.visits)
    return (*placed, *evaluation.unassigned)
