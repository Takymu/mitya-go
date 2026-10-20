"""Плагин time-windows: окна клиента, смены инженеров и цена переноса за окно; ожидание аварии ценит coverage-tiers."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from typing import Any

from pydantic import BaseModel, Field, model_validator

from planner.kernel import FROZEN, KERNEL
from planner.kernel.api import Nodes, PluginApi, View
from planner.kernel.evaluation import Evaluation, Explanation, Metric
from planner.kernel.manifest import Manifest
from planner.kernel.messages import Message, message
from planner.kernel.records import Engineer, Order, Visit
from planner.kernel.settings import DEPLOYER_ONLY
from planner.kernel.terms import (
    Constraint,
    Objective,
    OrderWindow,
    RouteWindow,
    SoftStart,
)

PLUGIN = "time-windows"
MINUTE = {"type": "integer"}
Tried = tuple[Visit, str | None]
FORMER = frozenset({"urgent_late_per_min"})
EMERGENCY_WAIT = "emergency-wait"
WAIT_PRICED = "wait-priced"


class Settings(BaseModel):
    """Перенос за окно при пересчёте, цена минуты переноса и её ярус (только деплойер)."""

    model_config = FROZEN

    reschedule: bool = False
    reschedule_per_min: int = Field(default=5_000, ge=0)
    tier: str = Field(default="km", json_schema_extra=DEPLOYER_ONLY)

    @model_validator(mode="before")
    @classmethod
    def without_former_keys(cls, values: Any) -> Any:
        """Ключи прежних версий из параметров сохранённых планов принимаются и ничего не меняют."""
        if not isinstance(values, Mapping):
            return values
        return {key: value for key, value in values.items() if key not in FORMER}


MANIFEST = Manifest(
    id=PLUGIN,
    version="1.0.0",
    contract="1.0",
    provides=("time-windows",),
    optional=(EMERGENCY_WAIT,),
    uses=("order-window", "route-window"),
    settings=Settings.model_json_schema(),
    fields={
        "order": {
            "window_start": MINUTE,
            "window_end": MINUTE,
            "priority": {"type": "string"},
            "priority_tier": {"type": "integer"},
        },
        "engineer": {"shift_start": MINUTE, "shift_end": MINUTE},
    },
    i18n=PLUGIN,
)


def register(api: PluginApi) -> None:
    """Вклады плагина."""
    api.add("constraints", constraints)
    api.add("objective", objective)
    api.add("explanations", explain)
    api.add("metrics", metrics)


def constraints(view: View, nodes: Nodes) -> Iterator[Constraint]:
    """Смена и окно клиента; при переносе окно тянется до конца последней смены, у аварии если её ожидание оценено."""
    shifts = {engineer_id: shift_of(view.get(Engineer, engineer_id)) for engineer_id in nodes.start_node}
    for engineer_id, shift in shifts.items():
        if shift is not None:
            yield RouteWindow(engineer_id, *shift)
    latest = max((shift[1] for shift in shifts.values() if shift is not None), default=0)
    stretched = rescheduling(view)
    waits_priced = view.query(EMERGENCY_WAIT, WAIT_PRICED, {}) is True
    for order_id in nodes.order_node:
        order = view.get(Order, order_id)
        window = window_of(order)
        if window is not None:
            moves = stretched and (waits_priced or not emergency(order))
            yield OrderWindow(order_id, window[0], max(window[1], latest) if moves else window[1])


def objective(view: View, nodes: Nodes) -> Iterator[Objective]:
    """При переносе минута за концом окна клиента; аварии границы переноса нет, её ожидание ценит coverage-tiers."""
    if not rescheduling(view):
        return
    settings = Settings.model_validate(view.settings)
    for order_id in nodes.order_node:
        order = view.get(Order, order_id)
        window = window_of(order)
        if window is not None and not emergency(order):
            yield SoftStart(order_id, "upper", window[1], settings.tier, settings.reschedule_per_min)


def explain(evaluation: Evaluation, view: View) -> Iterator[Explanation]:
    """Окно, прибытие и начало поставленной заявки, а у непоставленной, что не даёт успеть по времени."""
    for engineer_id, route in evaluation.routes.items():
        for visit in route.visits:
            window = window_of(view.get(Order, visit.order_id))
            if window is not None:
                yield Explanation(visit_line(window, visit), visit.order_id, engineer_id, "windows")
    for order_id, tried in probe(evaluation.unassigned, view).items():
        reason = unplaced(order_id, tried, view)
        if reason is not None:
            yield Explanation(reason, order_id=order_id, topic="windows")


def visit_line(window: tuple[int, int], visit: Visit) -> Message:
    """Окно с прибытием и началом или опоздание, если визит перенесён за окно."""
    if visit.start > window[1]:
        return message(PLUGIN, "late", begin=visit.start, end=window[1], minutes=visit.start - window[1])
    return message(PLUGIN, "window", start=window[0], end=window[1], arrival=visit.arrive, begin=visit.start)


def probe(order_ids: Sequence[str], view: View) -> dict[str, dict[str, Tried]]:
    """Каждая заявка с окном одна после замороженных визитов каждого инженера; за оценку по заявке на инженера."""
    frozen = {
        engineer_id: tuple(visit.order_id for visit in state.done)
        for engineer_id, state in view.day.engineers.items()
        if not state.closed
    }
    windows = {order_id: window for order_id in order_ids if (window := window_of(view.get(Order, order_id)))}
    left = {order_id: list(frozen) for order_id in windows} if frozen else {}
    found: dict[str, dict[str, Tried]] = {order_id: {} for order_id in left}
    while left:
        trial = spread(left)
        tested = {engineer_id: (*frozen[engineer_id], order_id) for engineer_id, order_id in trial.items()}
        evaluation = view.evaluate({**frozen, **tested})
        for engineer_id, order_id in trial.items():
            route = evaluation.routes.get(engineer_id)
            visit = next((item for item in route.visits if item.order_id == order_id), None) if route else None
            value = verdict(evaluation, engineer_id, order_id, visit, windows[order_id]) if visit else None
            if visit is not None:
                found[order_id][engineer_id] = (visit, value)
            if order_id in left:
                left[order_id].remove(engineer_id)
                if value == "fits" or not left[order_id]:
                    del left[order_id]
    return found


def spread(left: Mapping[str, list[str]]) -> dict[str, str]:
    """Заявка каждому инженеру: сначала разные заявки разным, затем свободным любая ещё не проверенная у них."""
    trial: dict[str, str] = {}
    for order_id, engineers in left.items():
        free = next((engineer_id for engineer_id in engineers if engineer_id not in trial), None)
        if free is not None:
            trial[free] = order_id
    for order_id, engineers in left.items():
        for engineer_id in engineers:
            trial.setdefault(engineer_id, order_id)
    return trial


def unplaced(order_id: str, tried: Mapping[str, Tried], view: View) -> Message | None:
    """Причина по пробам заявки у инженеров: обед, окно прошло, дорога или смены не дают успеть никому."""
    window = window_of(view.get(Order, order_id))
    if window is None:
        return None
    verdicts = {engineer_id: value for engineer_id, (_, value) in tried.items() if value is not None}
    values = set(verdicts.values())
    if not verdicts or "fits" in values:
        return None
    if "lunch" in values:
        return message(PLUGIN, "blocks-lunch")
    if values == {"after"} and any(starts_before(view, engineer_id, window) for engineer_id in verdicts):
        return message(PLUGIN, "too-late", start=window[0], end=window[1])
    if values == {"unreachable"}:
        nearest = min((tried[engineer_id][0] for engineer_id in verdicts), key=lambda visit: visit.travel_min)
        return message(
            PLUGIN, "unreachable", km=round(nearest.travel_m / 1000), minutes=nearest.travel_min, end=window[1]
        )
    work = next(tried[engineer_id][0] for engineer_id in verdicts)
    return message(PLUGIN, "shift-mismatch", start=window[0], end=window[1], minutes=work.finish - work.start)


def verdict(evaluation: Evaluation, engineer_id: str, order_id: str, visit: Visit, window: tuple[int, int]) -> str | None:
    """fits, lunch, unreachable, after (выезд не раньше конца окна) или shift-mismatch; None, если заявку не дать."""
    keys = {
        violation.message.key.removeprefix(f"{KERNEL}.violation.")
        for violation in evaluation.violations
        if violation.order_id in (order_id, None) and violation.engineer_id == engineer_id
    }
    if keys & {"allowed", "capacity"}:
        return None
    if "order-window" in keys:
        return "after" if visit.depart >= window[1] else "unreachable"
    if "route-window" in keys:
        return "shift-mismatch"
    return "lunch" if "break" in keys else "fits"


def starts_before(view: View, engineer_id: str, window: tuple[int, int]) -> bool:
    """Смена инженера начинается до конца окна: окно закрылось, пока он был занят или день уже шёл."""
    engineer = view.get(Engineer, engineer_id)
    shift = shift_of(engineer) if engineer else None
    return shift is None or shift[0] < window[1]


def metrics(evaluation: Evaluation, view: View) -> Iterator[Metric]:
    """Сколько визитов начинаются позже окна клиента и на сколько минут в сумме."""
    late = [
        visit.start - window[1]
        for route in evaluation.routes.values()
        for visit in route.visits
        if (window := window_of(view.get(Order, visit.order_id))) is not None and visit.start > window[1]
    ]
    yield Metric(f"{PLUGIN}.late-orders", len(late), message(PLUGIN, "metric.late-orders"), "lower", "count")
    yield Metric(f"{PLUGIN}.late-min", sum(late), message(PLUGIN, "metric.late-min"), "lower", "min")


def rescheduling(view: View) -> bool:
    """Перенос за окно разрешён, идёт пересчёт и движок сборки умеет цену опоздания; иначе окна жёсткие."""
    priced = view.supports is None or "soft-start-upper" in view.supports.features
    return Settings.model_validate(view.settings).reschedule and view.replanning and priced


def emergency(order: Order) -> bool:
    """Авария, как у coverage-tiers: приоритет urgent или первый ярус priority_tier."""
    return order.fields.get("priority") == "urgent" or order.fields.get("priority_tier") in (1, "1")


def shift_of(engineer: Engineer) -> tuple[int, int] | None:
    """Смена инженера в минутах дня."""
    return pair(engineer.fields.get("shift_start"), engineer.fields.get("shift_end"))


def window_of(order: Order | None) -> tuple[int, int] | None:
    """Окно клиента в минутах дня."""
    fields = order.fields if order else {}
    return pair(fields.get("window_start"), fields.get("window_end"))


def pair(start: Any, end: Any) -> tuple[int, int] | None:
    """Две минуты дня или None, если одной нет."""
    return (int(start), int(end)) if start is not None and end is not None else None
