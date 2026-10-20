"""Плагин rating: класс инженера по отзывам и режим приоритета качества после покрытия."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from planner.kernel import FROZEN
from planner.kernel.api import Moment, Nodes, PluginApi, Query, View, query_spec
from planner.kernel.changes import Put
from planner.kernel.evaluation import Evaluation, Explanation, Metric
from planner.kernel.manifest import Manifest
from planner.kernel.messages import message
from planner.kernel.records import Engineer, Order, RecordType, Route
from planner.kernel.terms import Objective, PairPrice
from planner.kernel.vocabulary import OrderSpec, RouteSpec

PLUGIN = "rating"
RATING = "rating"
URGENT = "urgent"
DROPPED = ("kernel.tier.plugin", "kernel.engine.dropped")

Tier = Literal["excellent", "good", "lower"]
RANKS: tuple[Tier, ...] = get_args(Tier)
BARRIERS = ("skill", "materials", "shift")
Source = Literal["feedback", "synthetic", "none"]


class Settings(BaseModel):
    """Приоритет качества, априорное среднее с весом в отзывах и пороги классов отличный и хороший."""

    model_config = FROZEN

    priority: bool = False
    prior_mean: float = Field(default=4.0, ge=1.0, le=5.0)
    prior_count: int = Field(default=5, ge=1, le=1000)
    excellent_from: float = Field(default=4.7, ge=1.0, le=5.0)
    good_from: float = Field(default=4.3, ge=1.0, le=5.0)

    @model_validator(mode="after")
    def ordered(self) -> Settings:
        """Порог хорошего класса не выше порога отличного, иначе хороший класс недостижим."""
        if self.good_from > self.excellent_from:
            raise ValueError("good_from > excellent_from")
        return self


class Review(BaseModel):
    """Отзыв от поставщика reviews: оценка 1-5, комментарий и время; у синтетической истории времени нет."""

    model_config = ConfigDict(frozen=True, extra="allow")

    stars: int = Field(ge=1, le=5)
    comment: str = ""
    at: str | None = None


class Rating(BaseModel):
    """Рейтинг инженера: средняя оценка, число отзывов, балл с априорным средним, класс, источник и последние отзывы."""

    model_config = FROZEN

    average: float | None
    count: int
    score: float
    tier: Tier
    source: Source
    reviews: tuple[Review, ...] = ()


@dataclass(frozen=True)
class Used:
    """Версия рейтинга записанного плана: id плана и класс, балл и число оценок каждого инженера дня."""

    id: str
    ratings: Mapping[str, tuple[Tier, float, int]]


@dataclass(frozen=True)
class Shown:
    """Класс, балл и число оценок инженера в объяснении плана."""

    tier: Tier
    score: float
    count: int


class NoArgs(BaseModel):
    """Запрос без аргументов."""

    model_config = FROZEN


class EngineerArgs(BaseModel):
    """Аргументы запроса рейтинга одного инженера."""

    model_config = FROZEN

    engineer_id: str


MANIFEST = Manifest(
    id=PLUGIN,
    version="1.0.0",
    contract="1.1",
    provides=("rating",),
    optional=("reviews",),
    settings=Settings.model_json_schema(),
    fields={"order": {"priority": {"type": "string"}}},
    queries={
        "engineer": query_spec(EngineerArgs, Rating),
        "tiers": query_spec(NoArgs, dict[str, Tier]),
        "priority": query_spec(NoArgs, bool),
    },
    i18n=PLUGIN,
)


def register(api: PluginApi) -> None:
    """Вклады плагина."""
    api.add("records", RecordType(f"{PLUGIN}.used", Used, planning_input=False))
    api.on("before:commit", remember)
    api.add("objective", objective)
    api.add("metrics", metrics)
    api.add("explanations", explain)
    api.add("queries", Query(engineer_rating, EngineerArgs, Rating), key="engineer")
    api.add("queries", Query(tiers, NoArgs, dict[str, Tier]), key="tiers")
    api.add("queries", Query(priority, NoArgs, bool), key="priority")


def remember(moment: Moment, view: View) -> list[Put] | None:
    """before:commit при приоритете качества: версия рейтинга всех инженеров дня записью Used с id плана."""
    plan = moment.plan
    if plan is None or not steered(view):
        return None
    return [
        Put(
            Used(
                plan.id,
                {engineer_id: (line.tier, line.score, line.count) for engineer_id, line in ratings(view).items()},
            )
        )
    ]


def objective(view: View, nodes: Nodes) -> Iterator[Objective]:
    """Приоритет качества: больше отличных, затем хороших; начало аварии решают опоздание и отправка, не рейтинг."""
    if not prioritised(view):
        return
    step = len(nodes.order_node) + 1
    price = {"excellent": 0, "good": step, "lower": step + 1}
    planned = [order_id for order_id in nodes.order_node if not urgent(view.get(Order, order_id))]
    for engineer_id in nodes.start_node:
        amount = price[rating_of(engineer_id, view).tier]
        yield from (PairPrice(engineer_id, order_id, RATING, amount) for order_id in planned if amount)


def urgent(order: Order | None) -> bool:
    """Авария, как у coverage-tiers: заявка с приоритетом urgent или первого яруса priority_tier."""
    fields = order.fields if order else {}
    return fields.get("priority") == URGENT or fields.get("priority_tier") in (1, "1")


def metrics(evaluation: Evaluation, view: View) -> Iterator[Metric]:
    """Визиты по классу, средний балл на визит, доля визитов без отзывов и число учтённых отзывов; без отзывов пусто."""
    if not view.provided("reviews"):
        return
    rated = routed(evaluation, view, {})
    visits = [line for engineer_id, line in rated.items() for _ in evaluation.routes[engineer_id].visits]
    for tier, better in (("excellent", "higher"), ("good", None), ("lower", None)):
        count = sum(visit.tier == tier for visit in visits)
        yield Metric(f"{PLUGIN}.{tier}", count, message(PLUGIN, f"metric.{tier}"), better, "count")
    average = round(sum(visit.score for visit in visits) / len(visits), 3) if visits else 0.0
    yield Metric(f"{PLUGIN}.average", average, message(PLUGIN, "metric.average"), "higher")
    unrated = round(sum(not visit.count for visit in visits) / len(visits), 3) if visits else 0.0
    yield Metric(f"{PLUGIN}.unrated", unrated, message(PLUGIN, "metric.unrated"), "lower", "share")
    used = sum(line.count for line in rated.values())
    yield Metric(f"{PLUGIN}.reviews-used", used, message(PLUGIN, "metric.reviews-used"), None, "count")


def explain(evaluation: Evaluation, view: View) -> Iterator[Explanation]:
    """При приоритете качества у каждой поставленной заявки, кроме аварии, строка с классом её инженера."""
    if not steered(view):
        return
    day = shown(view)
    rated = routed(evaluation, view, day)
    for engineer_id, line in rated.items():
        text = message(PLUGIN, "explain.tier", tier=line.tier, score=round(line.score, 2), count=line.count)
        visits = evaluation.routes[engineer_id].visits
        planned = (visit.order_id for visit in visits if not urgent(view.get(Order, visit.order_id)))
        yield from (Explanation(text, order_id, engineer_id, PLUGIN) for order_id in planned)
    yield from below_top(evaluation, view, day, rated)


def below_top(
    evaluation: Evaluation, view: View, day: Mapping[str, Rating | Shown], rated: Mapping[str, Rating | Shown]
) -> Iterator[Explanation]:
    """У заявки инженера ниже верхнего класса работающих в расчёте инженеров дня строка причины по данным экземпляра."""
    instance = view.instance()
    routes = {spec.id: spec for spec in instance.routes}
    working = {engineer_id: line.tier for engineer_id, line in day.items() if engineer_id in routes}
    if not working:
        return
    top = min(working.values(), key=RANKS.index)
    best = [routes[engineer_id] for engineer_id, tier in working.items() if tier == top]
    orders = {spec.id: spec for spec in instance.orders}
    for engineer_id, line in rated.items():
        if RANKS.index(line.tier) <= RANKS.index(top):
            continue
        for visit in evaluation.routes[engineer_id].visits:
            spec = orders.get(visit.order_id)
            if spec and (reason := below_reason(spec, best, evaluation, view)):
                text = message(PLUGIN, f"below.{reason}", tier=top)
                yield Explanation(text, visit.order_id, engineer_id, PLUGIN)


def below_reason(order: OrderSpec, best: list[RouteSpec], evaluation: Evaluation, view: View) -> str | None:
    """Первая причина, закрывающая каждого лучшего; иначе авария, занятость всех лучших в окне заявки или ничего."""
    shared = set.intersection(*(barriers(order, route) for route in best))
    if common := next((reason for reason in BARRIERS if reason in shared), None):
        return common
    if urgent(view.get(Order, order.id)):
        return "emergency"
    return "window" if all(busy(order, evaluation.routes.get(route.id)) for route in best) else None


def busy(order: OrderSpec, route: Route | None) -> bool:
    """У инженера в плане есть визит с дорогой в окне заявки; у заявки без окна любой визит дня."""
    window = order.window
    visits = route.visits if route else ()
    return any(not window or (visit.depart <= window.end and window.start <= visit.finish) for visit in visits)


def barriers(order: OrderSpec, route: RouteSpec) -> set[str]:
    """Причины из данных экземпляра, по которым инженер не берёт заявку: нет допуска, мал запас, смена вне окна."""
    window = order.window
    found = {
        "skill": order.allowed is not None and route.id not in order.allowed,
        "materials": any(route.capacity.get(kind, 0) < amount for kind, amount in order.demand.items()),
        "shift": bool(window and route.window and (window.end < route.window.start or route.window.end < window.start)),
    }
    return {reason for reason, closes in found.items() if closes}


def engineer_rating(args: Mapping[str, Any], view: View) -> Rating:
    """Рейтинг инженера дня для карточки; инженера нет в дне: отказ unknown-engineer."""
    engineer_id = args["engineer_id"]
    if view.get(Engineer, engineer_id) is None:
        raise ValueError(message(PLUGIN, "unknown-engineer", engineer=engineer_id))
    return rating_of(engineer_id, view)


def tiers(args: Mapping[str, Any], view: View) -> dict[str, str]:
    """Класс каждого инженера дня для резерва и аварий; без отзывов пусто."""
    return {engineer_id: rated.tier for engineer_id, rated in ratings(view).items()}


def priority(args: Mapping[str, Any], view: View) -> bool:
    """Приоритет рейтинга включён в доступном ярусе цели."""
    return prioritised(view) and RATING in view.kernel.tiers


def prioritised(view: View) -> bool:
    """Режим приоритета качества включён и поставщик отзывов есть."""
    return Settings.model_validate(view.settings).priority and view.provided("reviews")


def steered(view: View) -> bool:
    """Приоритет качества вошёл в расчёт: ярус rating в порядке ярусов, заметки плана не отбросили цель."""
    notes = view.plan.notes if view.plan else ()
    dropped = any(note.key in DROPPED and note.params.get("plugin") == PLUGIN for note in notes)
    return prioritised(view) and RATING in view.kernel.tiers and not dropped


def routed(evaluation: Evaluation, view: View, known: Mapping[str, Rating | Shown]) -> dict[str, Rating | Shown]:
    """Рейтинг инженера каждого маршрута с визитами из known или по отзывам, если его нет в записях вида."""
    return {
        engineer_id: known.get(engineer_id) or rating_of(engineer_id, view)
        for engineer_id, route in evaluation.routes.items()
        if route.visits
    }


def ratings(view: View) -> dict[str, Rating]:
    """Рейтинг каждого инженера дня; без поставщика отзывов пусто, и плагин не влияет на план."""
    if not view.provided("reviews"):
        return {}
    return {engineer.id: rating_of(engineer.id, view) for engineer in view.all(Engineer)}


def shown(view: View) -> dict[str, Shown | Rating]:
    """Рейтинг записанного плана из Used, иначе живой рейтинг инженеров дня."""
    used = view.get(Used, view.plan.id) if view.plan else None
    if used is None:
        return ratings(view)
    return {engineer_id: Shown(*line) for engineer_id, line in used.ratings.items()}


def rating_of(engineer_id: str, view: View) -> Rating:
    """Балл по отзывам с априорным средним prior_mean весом prior_count и класс по порогам настроек."""
    settings = Settings.model_validate(view.settings)
    reviews = reviews_of(engineer_id, view)
    stars = [review.stars for review in reviews]
    feedback = sorted((review for review in reviews if review.at), key=lambda review: review.at, reverse=True)
    history = [review for review in reviews if not review.at]
    score = (sum(stars) + settings.prior_count * settings.prior_mean) / (len(stars) + settings.prior_count)
    tier = "excellent" if score >= settings.excellent_from else "good" if score >= settings.good_from else "lower"
    return Rating(
        average=round(sum(stars) / len(stars), 3) if stars else None,
        count=len(stars),
        score=round(score, 6),
        tier=tier,
        source="feedback" if feedback else "synthetic" if history else "none",
        reviews=tuple([*feedback, *reversed(history)]),
    )


def reviews_of(engineer_id: str, view: View) -> list[Review]:
    """Отзывы от поставщика reviews; ответ не списком и отзывы другой формы не берутся."""
    answer = view.query("reviews", "of", {"engineer_id": engineer_id})
    found = map(review_of, answer) if isinstance(answer, list) else ()
    return [review for review in found if review is not None]


def review_of(item: Any) -> Review | None:
    """Отзыв из ответа поставщика; другая форма или оценка вне 1-5: None."""
    try:
        return Review.model_validate(item)
    except ValidationError:
        return None
