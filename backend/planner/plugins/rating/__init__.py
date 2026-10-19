"""Плагин rating: класс инженера по отзывам и режим приоритета качества после покрытия."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from planner.kernel import FROZEN
from planner.kernel.api import Nodes, PluginApi, Query, View, query_spec
from planner.kernel.evaluation import Evaluation, Explanation, Metric
from planner.kernel.manifest import Manifest
from planner.kernel.messages import message
from planner.kernel.records import Engineer, Order
from planner.kernel.terms import Objective, PairPrice, SoftStart

PLUGIN = "rating"
RATING = "rating"
RESPONSE = "response"
DROPPED = ("kernel.tier.plugin", "kernel.engine.dropped")

Tier = Literal["excellent", "good", "lower"]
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
    fields={"order": {"priority": {"type": "string"}, "window_start": {"type": "integer"}}},
    queries={"engineer": query_spec(EngineerArgs, Rating), "tiers": query_spec(NoArgs, dict[str, Tier])},
    i18n=PLUGIN,
)


def register(api: PluginApi) -> None:
    """Вклады плагина."""
    api.add("objective", objective)
    api.add("metrics", metrics)
    api.add("explanations", explain)
    api.add("queries", Query(engineer_rating, EngineerArgs, Rating), key="engineer")
    api.add("queries", Query(tiers, NoArgs, dict[str, Tier]), key="tiers")


def objective(view: View, nodes: Nodes) -> Iterator[Objective]:
    """Приоритет качества: больше отличных, затем хороших; начало аварии в ярусе response выше рейтинга."""
    if not prioritised(view):
        return
    step = len(nodes.order_node) + 1
    price = {"excellent": 0, "good": step, "lower": step + 1}
    for engineer_id in nodes.start_node:
        amount = price[rating_of(engineer_id, view).tier]
        yield from (PairPrice(engineer_id, order_id, RATING, amount) for order_id in nodes.order_node if amount)
    for order_id in nodes.order_node:
        order = view.get(Order, order_id)
        if order and order.fields.get("priority") == "urgent":
            yield SoftStart(order_id, "upper", response_bound(order, view), RESPONSE, 1)


def response_bound(order: Order, view: View) -> int:
    """Начало окна аварии, но не раньше, чем освободится первый инженер дня."""
    free = min((state.free_at for state in view.day.engineers.values()), default=0)
    return max(order.fields.get("window_start", 0), free)


def metrics(evaluation: Evaluation, view: View) -> Iterator[Metric]:
    """Визиты по классу инженера и средний балл инженера на визит; без поставщика отзывов показателей нет."""
    if not view.provided("reviews"):
        return
    rated = routed(evaluation, view)
    visits = [line for engineer_id, line in rated.items() for _ in evaluation.routes[engineer_id].visits]
    for tier, better in (("excellent", "higher"), ("good", None), ("lower", None)):
        count = sum(visit.tier == tier for visit in visits)
        yield Metric(f"{PLUGIN}.{tier}", count, message(PLUGIN, f"metric.{tier}"), better, "count")
    average = round(sum(visit.score for visit in visits) / len(visits), 3) if visits else 0.0
    yield Metric(f"{PLUGIN}.average", average, message(PLUGIN, "metric.average"), "higher")


def explain(evaluation: Evaluation, view: View) -> Iterator[Explanation]:
    """При приоритете качества у каждой поставленной заявки строка с классом её инженера."""
    if not steered(view):
        return
    for engineer_id, line in routed(evaluation, view).items():
        text = message(PLUGIN, "explain.tier", tier=line.tier, score=round(line.score, 2), count=line.count)
        visits = evaluation.routes[engineer_id].visits
        yield from (Explanation(text, visit.order_id, engineer_id, PLUGIN) for visit in visits)


def engineer_rating(args: Mapping[str, Any], view: View) -> Rating:
    """Рейтинг инженера дня для карточки; инженера нет в дне: отказ unknown-engineer."""
    engineer_id = args["engineer_id"]
    if view.get(Engineer, engineer_id) is None:
        raise ValueError(message(PLUGIN, "unknown-engineer", engineer=engineer_id))
    return rating_of(engineer_id, view)


def tiers(args: Mapping[str, Any], view: View) -> dict[str, str]:
    """Класс каждого инженера дня для резерва и аварий; без отзывов пусто."""
    return {engineer_id: rated.tier for engineer_id, rated in ratings(view).items()}


def prioritised(view: View) -> bool:
    """Режим приоритета качества включён и поставщик отзывов есть."""
    return Settings.model_validate(view.settings).priority and view.provided("reviews")


def steered(view: View) -> bool:
    """Приоритет качества вошёл в расчёт: ярусы response и rating в порядке ярусов, заметки плана не отбросили цель."""
    notes = view.plan.notes if view.plan else ()
    dropped = any(note.key in DROPPED and note.params.get("plugin") == PLUGIN for note in notes)
    return prioritised(view) and {RESPONSE, RATING} <= set(view.kernel.tiers) and not dropped


def routed(evaluation: Evaluation, view: View) -> dict[str, Rating]:
    """Рейтинг инженера каждого маршрута с визитами, и того, кого нет в записях вида, например из черновика."""
    return {
        engineer_id: rating_of(engineer_id, view) for engineer_id, route in evaluation.routes.items() if route.visits
    }


def ratings(view: View) -> dict[str, Rating]:
    """Рейтинг каждого инженера дня; без поставщика отзывов пусто, и плагин не влияет на план."""
    if not view.provided("reviews"):
        return {}
    return {engineer.id: rating_of(engineer.id, view) for engineer in view.all(Engineer)}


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
        reviews=tuple([*feedback, *reversed(history)][:5]),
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
