"""Плагин coverage-tiers: аварии выше всех заявок, подключение весом в ремонтах, пробег в цели, показатели покрытия."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator, Mapping
from typing import Any, Literal

from pydantic import BaseModel, Field

from planner.kernel import FROZEN
from planner.kernel.api import Nodes, PluginApi, Query, View, query_spec
from planner.kernel.evaluation import Evaluation, Explanation, Metric
from planner.kernel.manifest import Manifest
from planner.kernel.messages import message
from planner.kernel.records import Engineer, Order
from planner.kernel.terms import DistancePrice, DropPrice, Objective, SoftStart
from planner.kernel.views import NoArgs

EMERGENCY = "emergency"
COVERAGE = "coverage"
KM = "km"
TIERS = (EMERGENCY, COVERAGE, KM)
WAIT_PRICED = "wait-priced"
REPAIR = 10
LATE_PER_MIN_MAX = 1000
RESPONSE_NORM_MIN = 120
TIER_NAMES = {1: "emergency", 2: "connection", 3: "repair"}
METRIC_NAMES = (*TIER_NAMES.values(), "addon")
ADDON = "дозаказ"


class Settings(BaseModel):
    """connection_weight: ремонтов в подключении с шагом 0,1; late_per_min: цена минуты ожидания аварии."""

    model_config = FROZEN

    connection_weight: float = Field(default=2.5, ge=0.1, le=10.0, multiple_of=0.1)
    late_per_min: int = Field(default=50, ge=0, le=LATE_PER_MIN_MAX)
    live_late_per_min: int = Field(default=LATE_PER_MIN_MAX, ge=0, le=LATE_PER_MIN_MAX)


MANIFEST = Manifest(
    id="coverage-tiers",
    version="1.0.0",
    contract="1.1",
    provides=("emergency-wait",),
    uses=("drop-price", "distance-price"),
    queries={WAIT_PRICED: query_spec(NoArgs, bool)},
    settings=Settings.model_json_schema(),
    fields={
        "order": {
            "priority": {"type": "string"},
            "priority_tier": {"type": "integer"},
            "window_start": {"type": "integer"},
            "reported_live": {"type": "boolean"},
            "reported_at": {"type": "integer"},
            "work_type": {"type": "string"},
            "normative": {"type": "string"},
        },
        "engineer": {"shift_start": {"type": "integer"}},
    },
    i18n="coverage-tiers",
)


def register(api: PluginApi) -> None:
    """Вклады плагина."""
    api.add("objective", objective)
    api.add("metrics", metrics)
    api.add("explanations", explain)
    api.add("queries", Query(wait_priced, NoArgs, bool), key=WAIT_PRICED)


def objective(view: View, nodes: Nodes) -> Iterator[Objective]:
    """Авария только в ярусе аварий, остальные в ярусе покрытия в ремонтах, метр пробега в ярусе км."""
    settings = Settings.model_validate(view.settings)
    engineers = (view.get(Engineer, engineer_id) for engineer_id in nodes.start_node)
    earliest = min((ready(view, engineer) for engineer in engineers), default=view.day.at)
    for order_id in nodes.order_node:
        order = view.get(Order, order_id)
        tier = tier_of(order)
        if tier == 1:
            waits_from = max(int(order.fields.get("window_start") or 0), earliest)
            yield DropPrice(order_id, EMERGENCY, 1)
            yield SoftStart(order_id, "upper", waits_from, KM, late_per_min(order, settings))
        else:
            weight = settings.connection_weight if tier == 2 else 1.0
            yield DropPrice(order_id, COVERAGE, round(REPAIR * weight))
    yield DistancePrice(KM, 1)


def wait_priced(args: Mapping[str, Any], view: View) -> bool:
    """Ожидание аварии оценено: все ярусы цели есть в порядке ярусов базы, иначе база отбрасывает цель целиком."""
    return set(TIERS) <= set(view.kernel.tiers)


def metrics(evaluation: Evaluation, view: View) -> Iterator[Metric]:
    """Поставлено по ярусам и реакция на аварию от сообщения до начала работ по временам валидатора."""
    visits = [visit for route in evaluation.routes.values() for visit in route.visits]
    orders = {visit.order_id: view.get(Order, visit.order_id) for visit in visits}
    placed = Counter(metric_name(order) for order in orders.values())
    for name in METRIC_NAMES:
        yield metric(name, placed[name], "higher", "count")
    response = sorted(
        visit.start - reported for visit in visits if (reported := reported_at(orders[visit.order_id])) is not None
    )
    if not response:
        return
    yield metric("response-median", response[len(response) // 2], "lower", "min")
    yield metric("response-max", response[-1], "lower", "min")
    over = sum(value > RESPONSE_NORM_MIN for value in response)
    yield metric("response-over-norm", over, "lower", "count", norm=RESPONSE_NORM_MIN)


def metric(name: str, value: float, better: Literal["higher", "lower"], unit: str, **params: int) -> Metric:
    """Показатель плагина с подписью из его словаря."""
    return Metric(f"{MANIFEST.id}.{name}", value, message(MANIFEST.id, f"metric.{name}", **params), better, unit)


def reported_at(order: Order | None) -> int | None:
    """Минута сообщения об аварии; у прочих заявок и аварий без неё None."""
    return order.fields.get("reported_at") if order and tier_of(order) == 1 else None


def explain(evaluation: Evaluation, view: View) -> Iterator[Explanation]:
    """Строка плана с весом подключения и строка каждой аварии, не поставленной в этом расчёте."""
    weight = Settings.model_validate(view.settings).connection_weight
    yield Explanation(message(MANIFEST.id, "explain.connection-weight", weight=weight), topic="coverage")
    for order_id in evaluation.unassigned:
        if tier_of(view.get(Order, order_id)) == 1:
            yield Explanation(message(MANIFEST.id, "explain.emergency-not-placed"), order_id=order_id, topic="coverage")


def ready(view: View, engineer: Engineer) -> int:
    """С какой минуты инженер может начать: смена, готовность к выезду, конец замороженной работы или текущая минута."""
    state = view.day.engineers.get(engineer.id)
    start = view.start_point(engineer)
    ready_at = start.ready_at if start else None
    shift_start = int(engineer.fields.get("shift_start") or 0)
    return max(shift_start, ready_at or 0, state.free_at if state else view.day.at)


def late_per_min(order: Order, settings: Settings) -> int:
    """Авария, пришедшая в течение дня, ждёт дороже аварии из утренней выгрузки."""
    return settings.live_late_per_min if order.fields.get("reported_live") else settings.late_per_min


def metric_name(order: Order | None) -> str | None:
    """Строка покрытия заявки: дозаказ в ярусе ремонтов считается отдельно, вес в цели у него как у ремонта."""
    tier = tier_of(order)
    return "addon" if tier == 3 and add_on(order) else TIER_NAMES.get(tier)


def add_on(order: Order | None) -> bool:
    """Дозаказ по типу работ BK или по нормативу, которым импорт классифицировал тип HD."""
    fields = order.fields if order else {}
    work_type, normative = (str(fields.get(name) or "").strip().casefold() for name in ("work_type", "normative"))
    return work_type == ADDON or normative.startswith(ADDON)


def tier_of(order: Order | None) -> int:
    """Ярус заявки как в выгрузке: 1 авария, 2 подключение, 3 ремонт и прочее."""
    fields = order.fields if order else {}
    return 1 if fields.get("priority") == "urgent" else min(int(fields.get("priority_tier") or 3), 3)
