"""Плагин execution-facts: подтверждение выполненной работы фактами статуса и отзывы клиента с запуском дня."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta
from itertools import accumulate
from typing import Any

from pydantic import BaseModel, Field

from planner.kernel import FROZEN
from planner.kernel.api import PluginApi, Query, View, query_spec
from planner.kernel.changes import Block, Change, Delete, Put
from planner.kernel.manifest import Manifest
from planner.kernel.messages import message
from planner.kernel.records import (
    ARRIVED,
    DEPARTED,
    FINISHED,
    INTERRUPTED,
    ORDER_CANCELLED,
    STARTED,
    Day,
    Engineer,
    Event,
    Order,
    Plan,
    RecordType,
    StatusFact,
    Visit,
)
from planner.kernel.views import NoArgs
from planner.plugins.execution_facts.history import past_orders, synthetic

ID = "execution-facts"
STAGES = (DEPARTED, ARRIVED, STARTED, FINISHED)
SELECTED = "selected"
MAX_COMMENT = 1000


@dataclass(frozen=True)
class Feedback:
    """Отзыв клиента о работе; id это `<run>:<order_id>`, run это запуск дня (execution_id), person это человек."""

    id: str
    engineer_id: str
    person: str
    order_id: str
    stars: int
    comment: str
    run: str
    at: str


class ReviewsArgs(BaseModel):
    """Аргументы запроса of: инженер."""

    model_config = FROZEN

    engineer_id: str = Field(min_length=1)


class PastOrder(BaseModel):
    """Прошлая заявка отзыва синтетической истории: номер, тип, адрес, дата, время на месте и итог."""

    model_config = FROZEN

    id: str
    work_type: str
    task: str
    address: str
    lat: float
    lon: float
    date: str
    planned_min: int
    actual_min: int
    arrive: str
    finish: str
    result: str


class Review(BaseModel):
    """Отзыв в ответе of; у синтетической истории оценка и прошлая заявка."""

    model_config = FROZEN

    stars: int = Field(ge=1, le=5)
    comment: str = ""
    order_id: str | None = None
    run: str | None = None
    at: str | None = None
    past: PastOrder | None = None


MANIFEST = Manifest(
    id=ID,
    version="1.0.0",
    contract="1.0",
    provides=("reviews",),
    fields={
        "engineer": {"workforce_id": {"type": "string"}},
        "order": {"work_type": {"type": "string"}, "hd_type": {"type": "string"}},
    },
    queries={"of": query_spec(ReviewsArgs, list[Review]), "mine": query_spec(NoArgs, list[Review])},
    i18n=ID,
)


def register(api: PluginApi) -> None:
    """Вклады плагина."""
    api.add("records", RecordType(f"{ID}.feedback", Feedback, scope="global"))
    api.add("commands", complete, "complete")
    api.add("commands", feedback, "feedback")
    api.add("commands", withdraw, "withdraw")
    api.add("queries", completion, "completion")
    api.add("queries", Query(reviews_of, ReviewsArgs, list[Review]), "of")
    api.add("queries", Query(my_reviews, NoArgs, list[Review]), "mine")


def complete(args: Mapping[str, Any], view: View) -> Sequence[Change] | Block:
    """Недостающие факты статуса визита по его расписанию в дне, не раньше фактов с поля; повтор ничего не меняет."""
    order_id = str(args.get("order_id", ""))
    done = finished(order_id, view)
    if done:
        if "engineer_id" in args and args["engineer_id"] != done.engineer_id:
            return Block(message(ID, "other-engineer"))
        return []
    if any(event.kind == ORDER_CANCELLED and event.data.get("order_id") == order_id for event in view.all(Event)):
        return Block(message(ID, "cancelled"))
    engineer_id, visit = _visit(order_id, view)
    if visit is None:
        return Block(message(ID, "not-started" if _assigned(order_id, view) else "not-assigned"))
    if "engineer_id" in args and args["engineer_id"] != engineer_id:
        return Block(message(ID, "other-engineer"))
    finish = _finish(order_id, visit, view)
    if view.day.at < finish:
        return Block(message(ID, "not-finished", finish=finish))
    known = _attempt(engineer_id, order_id, view)
    minutes = (visit.depart, visit.arrive, visit.start, finish)
    seconds = accumulate((known.get(status, minute * 60) for status, minute in zip(STAGES, minutes, strict=True)), max)
    stages = ((status, at_s) for status, at_s in zip(STAGES, seconds, strict=True) if status not in known)
    return [Put(StatusFact(engineer_id, order_id, status, at_s, ID)) for status, at_s in stages]


def feedback(args: Mapping[str, Any], view: View) -> Sequence[Change] | Block:
    """Отзыв о подтверждённой работе запуска дня и заново её факт finished, чтобы чужая отмена работы получила отказ."""
    order_id, stars = str(args.get("order_id", "")), args.get("stars")
    comment = "" if args.get("comment") is None else args["comment"]
    if type(stars) is not int or not 1 <= stars <= 5:
        return Block(message(ID, "stars"))
    if not isinstance(comment, str):
        return Block(message(ID, "comment-text"))
    if len(comment) > MAX_COMMENT:
        return Block(message(ID, "comment", max=MAX_COMMENT))
    done = finished(order_id, view)
    if done is None:
        return Block(message(ID, "not-completed"))
    if "engineer_id" in args and args["engineer_id"] != done.engineer_id:
        return Block(message(ID, "other-engineer"))
    run = view.day.day_id
    person = _person(done.engineer_id, view)
    at = datetime.combine(_today(view), time(), tzinfo=datetime.fromisoformat(view.now).tzinfo) + timedelta(seconds=view.day.at_s)
    return [
        Put(Feedback(f"{run}:{order_id}", done.engineer_id, person, order_id, stars, comment, run, at.isoformat())),
        Put(done),
    ]


def withdraw(args: Mapping[str, Any], view: View) -> Sequence[Change] | Block:
    """Отозвать отзыв текущего запуска дня, сохранив подтверждение работы."""
    order_id = str(args.get("order_id", ""))
    done = finished(order_id, view)
    if done is None:
        return Block(message(ID, "not-completed"))
    if "engineer_id" in args and args["engineer_id"] != done.engineer_id:
        return Block(message(ID, "other-engineer"))
    review_id = f"{view.day.day_id}:{order_id}"
    return [Delete(Feedback, review_id)] if view.get(Feedback, review_id) else []


def completion(args: Mapping[str, Any], view: View) -> dict[str, Any]:
    """Карточке заявки: факт finished и отзыв этого запуска дня, или None."""
    order_id = str(args.get("order_id", ""))
    done, review = finished(order_id, view), view.get(Feedback, f"{view.day.day_id}:{order_id}")
    if view.actor.kind == "device" and review and review.engineer_id != view.actor.subject:
        review = None
    return {"completion": asdict(done) if done else None, "feedback": asdict(review) if review else None}


def reviews_of(args: Mapping[str, Any], view: View) -> list[Review]:
    """Отзывы о человеке за инженером по времени: сначала синтетическая история, затем отзывы всех дней."""
    engineer_id = args["engineer_id"]
    if view.actor.kind == "device":
        return my_reviews(args, view) if engineer_id == view.actor.subject else []
    person = _person(engineer_id, view)
    given = sorted((item for item in view.all(Feedback) if item.person == person), key=lambda item: item.at)
    engineer = view.get(Engineer, engineer_id)
    workforce = "reserve-pool" if engineer and engineer.fields.get("rating_tier") else _workforce(engineer_id, view)
    stars = synthetic(engineer_id, workforce)
    past = past_orders(engineer_id, workforce, stars, _pool(view), _today(view)) or [None] * len(stars)
    history = [Review(stars=mark, past=order) for mark, order in zip(stars, past, strict=True)]
    return history + [
        Review(stars=item.stars, comment=item.comment, order_id=item.order_id, run=item.run, at=item.at)
        for item in given
    ]


def my_reviews(args: Mapping[str, Any], view: View) -> list[Review]:
    """Отзывы текущего дня только для инженера устройства из проверенного токена."""
    if view.actor.kind != "device" or not view.actor.subject:
        return []
    return [
        Review(stars=item.stars, comment=item.comment, order_id=item.order_id, run=item.run, at=item.at)
        for item in sorted(view.all(Feedback), key=lambda item: item.at)
        if item.engineer_id == view.actor.subject and item.run == view.day.day_id
    ]


def _pool(view: View) -> list[dict[str, Any]]:
    """Адреса и типы работ заявок дня с точкой, по id: из них берутся прошлые заявки истории."""
    orders = sorted((order for order in view.all(Order) if order.point), key=lambda order: order.id)
    return [
        {
            "work_type": str(order.fields.get("work_type") or ""),
            "task": str(order.fields.get("hd_type") or ""),
            "address": order.point.address,
            "lat": order.point.lat,
            "lon": order.point.lon,
            "planned_min": view.duration(order) or 60,
        }
        for order in orders
        if order.point and order.fields.get("work_type")
    ]


def _today(view: View) -> date:
    """Дата дня, иначе дата текущего момента."""
    day = view.get(Day, view.day.day_id)
    return date.fromisoformat((day.date if day else view.now)[:10])


def finished(order_id: str, view: View) -> StatusFact | None:
    """Факт finished по заявке не позже часов дня."""
    return next(
        (
            fact
            for fact in view.all(StatusFact)
            if fact.order_id == order_id and fact.status == FINISHED and fact.at_s <= view.day.at_s
        ),
        None,
    )


def _visit(order_id: str, view: View) -> tuple[str, Visit | None]:
    """Замороженный визит заявки в дне: начатый к минуте дня по фактам или по расписанию выбранного плана."""
    done = ((state.engineer_id, visit) for state in view.day.engineers.values() for visit in state.done)
    return next(((engineer_id, visit) for engineer_id, visit in done if visit.order_id == order_id), ("", None))


def _finish(order_id: str, visit: Visit, view: View) -> int:
    """Расчётный конец работы: по расписанию дня, но не раньше начала работы плюс её длительность."""
    order = view.get(Order, order_id)
    work = view.duration(order) if order else None
    return max(visit.finish, visit.start + (work or 0))


def _assigned(order_id: str, view: View) -> bool:
    """Заявка стоит в маршруте выбранного плана дня."""
    plans = (plan for plan in view.all(Plan) if plan.status == SELECTED)
    return any(order_id in route for plan in plans for route in plan.routes.values())


def _attempt(engineer_id: str, order_id: str, view: View) -> dict[str, int]:
    """Секунды фактов текущей попытки визита по статусу: после последнего interrupted."""
    own = [
        fact
        for fact in view.all(StatusFact)
        if (fact.engineer_id, fact.order_id) == (engineer_id, order_id) and fact.at_s <= view.day.at_s
    ]
    since = max((fact.at_s for fact in own if fact.status == INTERRUPTED), default=-1)
    return {fact.status: fact.at_s for fact in own if fact.at_s > since}


def _person(engineer_id: str, view: View) -> str:
    """Человек за инженером в разных днях и участках: `<workforce_id>:<id>`."""
    return f"{_workforce(engineer_id, view)}:{engineer_id}"


def _workforce(engineer_id: str, view: View) -> str:
    engineer = view.get(Engineer, engineer_id)
    return str(engineer.fields.get("workforce_id", "")) if engineer else ""
