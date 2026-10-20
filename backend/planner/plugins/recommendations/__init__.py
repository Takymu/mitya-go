"""Плагин recommendations: заявке вне плана другое окно клиента сегодня или очередь следующего дня."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Annotated, Any

from pydantic import BaseModel, Field, model_validator

from planner.kernel import FROZEN
from planner.kernel.api import PluginApi, View
from planner.kernel.changes import Block, Change, Put
from planner.kernel.evaluation import Evaluation, Explanation, Recommendation
from planner.kernel.manifest import Manifest
from planner.kernel.messages import Message, message
from planner.kernel.records import ORDER_POSTPONED, Day, Engineer, Event, Order, RecordType
from planner.kernel.settings import DEPLOYER_ONLY
from planner.kernel.vocabulary import DAY_MIN
from planner.plugins.recommendations.window import ID, Found, agreed_order, displaced, metric_changes, nearest, offers

MINUTE = {"type": "integer"}
Minute = Annotated[int, Field(ge=0, le=DAY_MIN)]


class Settings(BaseModel):
    """Окна клиента, которые диспетчер может предложить, в минутах от полуночи; их задаёт только деплойер."""

    model_config = FROZEN

    windows: tuple[tuple[Minute, Minute], ...] = Field(
        default=tuple((hour * 60, hour * 60 + 120) for hour in range(10, 22, 2)),
        max_length=DAY_MIN // 60,
        json_schema_extra=DEPLOYER_ONLY,
    )

    @model_validator(mode="after")
    def _ordered(self) -> Settings:
        if any(start >= end for start, end in self.windows):
            raise ValueError("window start must come before its end")
        return self


@dataclass(frozen=True)
class Agreed:
    """Окно заявки, согласованное с клиентом, и её исходное официальное окно."""

    id: str
    start: int
    end: int
    official_start: int
    official_end: int


MANIFEST = Manifest(
    id=ID,
    version="1.0.0",
    contract="1.0",
    settings=Settings.model_json_schema(),
    fields={"order": {"window_start": MINUTE, "window_end": MINUTE, "priority": {"type": "string"}, "priority_tier": MINUTE}},
    i18n=ID,
    frontend=True,
)


def register(api: PluginApi) -> None:
    """Вклады плагина."""
    api.add("records", RecordType(f"{ID}.agreed", Agreed))
    api.add("recommendations", recommend)
    api.add("queries", nearest_window, "nearest")
    api.add("commands", today, "today")
    api.add("commands", tomorrow, "tomorrow")
    api.add("explanations", explain)


def recommend(evaluation: Evaluation, view: View) -> Iterator[Recommendation]:
    """Каждой заявке вне плана две команды: другое окно сегодня и очередь следующего дня."""
    for order_id in evaluation.unassigned:
        for action in ("today", "tomorrow"):
            yield Recommendation(order_id, message(ID, action), f"{ID}.{action}", {"order_id": order_id})


def nearest_window(args: Mapping[str, Any], view: View) -> dict[str, Any]:
    """Карточке заявки: ближайшее окно, инженер, начало и прирост пути; с limit до трёх вариантов с показателями."""
    windows = Settings.model_validate(view.settings).windows
    order_id = str(args.get("order_id", ""))
    found = offers(order_id, windows, view.day.at, view, _limit(args))
    if isinstance(found, Message):
        answer = {"available": False, "message": found.model_dump()}
        if "limit" in args and displaced(order_id, view) is None:
            answer["options"] = []
            answer["alternatives"] = _alternatives(order_id, found, view)
        return answer
    (start, end), name = found[0].window, view.get(Engineer, found[0].engineer_id).name
    answer = {
        "available": True,
        "window": [start, end],
        "engineer_id": found[0].engineer_id,
        "start": found[0].start,
        "added_m": found[0].added_m,
        "message": message(ID, "today.found", start=start, end=end, engineer=name, at=found[0].start).model_dump(),
    }
    if "limit" in args:
        answer["options"] = [_option(order_id, option, view) for option in found]
        answer["alternatives"] = _alternatives(order_id, found, view)
    return answer


def _limit(args: Mapping[str, Any]) -> int:
    limit = args.get("limit", 1)
    return min(max(limit, 1), 3) if isinstance(limit, int) else 1


def _option(order_id: str, found: Found, view: View) -> dict[str, Any]:
    order = view.get(Order, order_id)
    return {
        "window": list(found.window),
        "engineer_id": found.engineer_id,
        "start": found.start,
        "added_m": found.added_m,
        "metrics": metric_changes(order_id, found, view),
        "needs_agreement": found.window != (order.fields.get("window_start"), order.fields.get("window_end")),
    }


def _alternatives(order_id: str, today: list[Found] | Message, view: View) -> list[dict[str, Any]]:
    order = view.get(Order, order_id)
    start, end = order.fields.get("window_start"), order.fields.get("window_end")
    windows = [(start, end)] if start is not None and end is not None else []
    original = offers(order_id, windows, view.day.at, view, 1, original=True)
    alternatives = []
    for kind, found in (("original", original), ("today", today)):
        variant = {"kind": kind, "available": not isinstance(found, Message), "needs_agreement": kind == "today"}
        if isinstance(found, Message):
            no_original = kind == "original" and found.key in {f"{ID}.today.none", f"{ID}.no-engineer"}
            reason = message(ID, "original.none") if no_original else found
            variant["reason"] = reason.model_dump()
            variant["options"] = []
        else:
            variant["options"] = [_option(order_id, option, view) for option in found]
            if kind == "original":
                variant["command"] = "manual-edit.move"
                variant["args"] = {
                    "order_id": order_id,
                    "engineer_id": found[0].engineer_id,
                    "position": found[0].routes[found[0].engineer_id].index(order_id),
                }
            else:
                variant["command"] = f"{ID}.today"
        alternatives.append(variant)
    unavailable = isinstance(original, Message) and isinstance(today, Message)
    reason = today if unavailable else message(ID, "today.available")
    alternatives.append({
        "kind": "tomorrow",
        "available": unavailable and today.key in {f"{ID}.today.none", f"{ID}.no-engineer"},
        "needs_agreement": True,
        "date": _next_day(view),
        "reason": reason.model_dump(),
        "command": f"{ID}.tomorrow",
        "args": {"order_id": order_id},
    })
    return alternatives


def today(args: Mapping[str, Any], view: View) -> Sequence[Change] | Block:
    """Согласованное окно в заявку и вставка в маршрут, если в этом окне ещё есть место без сдвига других клиентов."""
    order_id = str(args.get("order_id", ""))
    if args.get("agreed") is not True:
        return Block(message(ID, "agreement"))
    agreed = [window for window in Settings.model_validate(view.settings).windows if list(window) == args.get("window")]
    found = nearest(order_id, agreed, 0, view)
    if isinstance(found, Message):
        return Block(message(ID, "today.changed") if found.key == f"{ID}.today.none" else found)
    order, (start, end) = view.get(Order, order_id), found.window
    first = Agreed(order_id, start, end, order.fields["window_start"], order.fields["window_end"])
    return [
        Put(agreed_order(order, found.window)),
        Put(replace(view.get(Agreed, order_id) or first, start=start, end=end)),
        Put(replace(view.plan, routes=found.routes, origin="manual")),
    ]


def tomorrow(args: Mapping[str, Any], view: View) -> Sequence[Change] | Block:
    """Событие order-postponed до конца дня: заявка уходит из пула сегодняшнего дня."""
    order_id = str(args.get("order_id", ""))
    if args.get("agreed") is not True:
        return Block(message(ID, "agreement"))
    problem = displaced(order_id, view)
    if problem is not None:
        return Block(problem)
    data = {"order_id": order_id, "until": DAY_MIN}
    return [Put(Event(f"{ID}.postpone.{order_id}", view.day.at, ORDER_POSTPONED, data))]


def explain(evaluation: Evaluation, view: View) -> Iterator[Explanation]:
    """Строки карточки заявки: согласованное окно и передача в очередь следующего дня."""
    for agreed in view.all(Agreed):
        line = message(
            ID,
            "agreed",
            start=agreed.start,
            end=agreed.end,
            official_start=agreed.official_start,
            official_end=agreed.official_end,
        )
        yield Explanation(line, order_id=agreed.id, topic=ID)
    for event in view.all(Event):
        if event.id.startswith(f"{ID}.postpone.") and event.at <= view.day.at:
            yield Explanation(message(ID, "postponed", date=_next_day(view)), order_id=event.data["order_id"], topic=ID)


def _next_day(view: View) -> str:
    return (date.fromisoformat(view.get(Day, view.day.day_id).date) + timedelta(days=1)).isoformat()
