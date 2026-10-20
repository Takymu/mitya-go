import sys
import time
from dataclasses import dataclass
from functools import cache
from typing import Any

import pytest
from pydantic import BaseModel

from planner.kernel.api import Query, StartPoint, query_spec
from planner.kernel.changes import Block, Delete, Put
from planner.kernel.messages import message
from planner.kernel.records import Day, Engineer, Order, Point, StatusFact
from planner.kernel.runtime import day, loader, read
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime, open_view
from planner.kernel.settings import Layer
from planner.kernel.terms import Allowed, Capacity, Demand, DropPrice, OrderWindow, RouteWindow, SoftStart
from planner.kernel.vocabulary import Solution, Supports
from planner.plugins.rating import DROPPED, Used

from tests.kernel.runtime.test_end_to_end import CLOCK, DEPOT, DISPATCHER, READY_AT, TOYS, module

TIERS = ("emergency", "pinned", "coverage", "rating", "engineers", "km")
DAY = Day(id="d1", date="2026-10-19")
ENGINEERS = tuple(
    Engineer(id=f"e{index}", name=name, mode="car") for index, name in enumerate(("Иванов", "Петров", "Сидоров"), 1)
)
ORDERS = (
    Order(id="o1", point=Point(55.76, 37.60), fields={"priority": "urgent", "window_start": 540}),
    *(Order(id=f"o{index}", point=Point(55.75 + index / 100, 37.60)) for index in range(2, 5)),
)
REVIEWS = {"e1": [3] * 5, "e2": [5] * 10 + [4] * 10, "e3": [5] * 20}
FEEDBACK = {}
ASKED = {"ids": []}


class ReviewsArgs(BaseModel):
    engineer_id: str


class Review(BaseModel):
    stars: int
    comment: str = ""
    at: str | None = None


def reviews_of(args, view):
    engineer_id = args["engineer_id"]
    ASKED["ids"].append(engineer_id)
    return [*({"stars": stars} for stars in REVIEWS.get(engineer_id, [])), *FEEDBACK.get(engineer_id, [])]


def reviews(api):
    api.add("queries", Query(reviews_of, ReviewsArgs, list[Review]), key="of")


ODD = {"answer": None}


def odd_reviews(api):
    api.add("queries", Query(lambda args, view: ODD["answer"], ReviewsArgs, Any), key="of")


def drop_prices(view, nodes):
    return [DropPrice(order_id, "emergency" if order_id == "o1" else "coverage", 1000) for order_id in nodes.order_node]


def coverage(api):
    api.add("objective", drop_prices)


LIMITS = {"terms": ()}


def limits(view, nodes):
    return LIMITS["terms"]


def emergency_wait(view, nodes):
    return [SoftStart("o1", "upper", 540, "km", 50)]


@dataclass(frozen=True)
class Cheapest:
    def solve(self, instance, progress, view):
        price = {(pair.route, pair.order): sum(pair.price.values()) for pair in instance.pairs}
        routes = {spec.id: [] for spec in instance.routes}
        for order in instance.orders:
            routes[min(routes, key=lambda route: (price.get((route, order.id), 0), route))].append(order.id)
        return Solution(instance_id=instance.id, routes={route: tuple(ids) for route, ids in routes.items()})


def start_without_e3(engineer, view):
    return None if engineer.id == "e3" else StartPoint(DEPOT, ready_at=READY_AT)


MINE = (
    module(
        "toy-order-duration",
        lambda api: api.add("duration", lambda order, view: order.fields["duration_min"]),
        provides=("duration",),
    ),
    module("toy-start-without-e3", lambda api: api.add("start-point", start_without_e3), provides=("start-point",)),
    module("toy-reviews", reviews, provides=("reviews",), queries={"of": query_spec(ReviewsArgs, list[Review])}),
    module("toy-odd-reviews", odd_reviews, provides=("reviews",), queries={"of": query_spec(ReviewsArgs, Any)}),
    module("toy-tiers", coverage, uses=("drop-price",)),
    module("toy-wait", lambda api: api.add("objective", emergency_wait)),
    module(
        "toy-limits",
        lambda api: api.add("constraints", limits),
        uses=("allowed", "capacity", "order-window", "route-window"),
    ),
    module(
        "toy-cheapest",
        lambda api: api.add("engine", Cheapest()),
        provides=("engine",),
        requires=("instance",),
        supports=Supports(features=frozenset({"route-window", "drop-price", "pair-price", "soft-start-upper"})),
    ),
    module(
        "toy-plain",
        lambda api: api.add("engine", Cheapest()),
        provides=("engine",),
        requires=("instance",),
        supports=Supports(features=frozenset({"route-window", "drop-price", "soft-start-upper"})),
    ),
)
PLUGINS = ("toy-start", "toy-travel", "toy-duration", "toy-reviews", "rating")
WITHOUT_REVIEWS = tuple(plugin for plugin in PLUGINS if plugin != "toy-reviews")
ODD_REVIEWS = (*WITHOUT_REVIEWS, "toy-odd-reviews")
PRIORITY = {"rating": {"priority": True}}
SCORED = (*PLUGINS, "toy-tiers")
DEPLOYED = (*SCORED, "toy-cheapest")
PLAIN = (*SCORED, "toy-plain")
STRICT = ("emergency", "coverage", "engineers", "km")


@pytest.fixture
def runtime_for(tmp_path, monkeypatch):
    for plugin in (*TOYS, *MINE):
        monkeypatch.setitem(sys.modules, plugin.__name__, plugin)

    def build(tiers=TIERS, deployed=DEPLOYED):
        deployer = Layer(name="deployer", plugins=deployed, settings={"kernel": {"tiers": list(tiers)}})
        registry = cache(lambda plugins: loader.load(plugins, deployer, tmp_path / "data", tmp_path / "cache"))
        store = open_store(tmp_path / "store", registry(deployed).record_types())
        store.apply(DAY.id, DISPATCHER, "kernel.import", [Put(DAY), *map(Put, ENGINEERS), *map(Put, ORDERS)], CLOCK)
        return Runtime(store=store, registry=registry, deployer=deployer, clock=lambda: CLOCK)

    return build


@pytest.fixture
def runtime(runtime_for):
    return runtime_for()


def view_of(runtime, plugins=PLUGINS, settings=None):
    params = day.params_for(runtime, (Layer(name="plan", plugins=plugins, settings=settings or {}),))
    return open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, 0), params)


@pytest.mark.parametrize(
    "rating",
    [{"prior_count": 10**400}, {"good_from": 4.8, "excellent_from": 4.7}, {"excellent_from": 4.2}],
    ids=["huge-prior", "inverted-thresholds", "excellent-below-the-default-good"],
)
def test_a_plan_with_unusable_rating_settings_is_refused_before_the_calculation(runtime, rating):
    params = day.params_for(runtime, (Layer(name="plan", settings={"rating": rating}),))

    assert params == Block(message("kernel", "plugin.settings", plugin="rating"))


def test_the_engineer_card_gets_the_rating_from_the_reviews_and_the_prior(runtime):
    answer = view_of(runtime).query("rating", "engineer", {"engineer_id": "e2"})

    assert answer == {
        "average": 4.5,
        "count": 20,
        "score": 4.4,
        "tier": "good",
        "source": "synthetic",
        "reviews": [{"stars": 4, "comment": "", "at": None}] * 10 + [{"stars": 5, "comment": "", "at": None}] * 10,
    }


@pytest.mark.parametrize("with_feedback", [False, True])
def test_demo_review_count_and_history_match_the_legacy_rating(runtime_for, with_feedback):
    from planner.core import personnel
    from planner.ingest.store import load
    from planner.plugins.execution_facts import Feedback

    plugins = (*WITHOUT_REVIEWS, "execution-facts")
    runtime = runtime_for(deployed=plugins)
    scenario = load("demo")
    for engineer in scenario.engineers:
        engineer.workforce_id = personnel.workforce_id(scenario)
    engineers = [
        Engineer(id=engineer.id, name=engineer.name, mode=engineer.transport.value, fields={"workforce_id": engineer.workforce_id})
        for engineer in scenario.engineers
    ]
    feedback = [
        Feedback("r1", "E01", "vostok:E01", "A", 5, "вчера", DAY.id, "2026-10-18T12:00:00+03:00"),
        Feedback("r2", "E01", "vostok:E01", "B", 4, "сегодня", DAY.id, "2026-10-19T12:00:00+03:00"),
        Feedback("r3", "E01", "vostok:E01", "C", 2, "позавчера", DAY.id, "2026-10-17T12:00:00+03:00"),
    ] if with_feedback else []
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.import", [*map(Put, engineers), *map(Put, feedback)], CLOCK)
    view = view_of(runtime, plugins=plugins)
    data = {"feedback": {item.id: {"person_key": item.person, "stars": item.stars, "updated_at": item.at} for item in feedback}}

    for engineer in scenario.engineers:
        answer = view.query("rating", "engineer", {"engineer_id": engineer.id})
        legacy = personnel.rating(engineer, data)

        assert answer["count"] == len(answer["reviews"]) == legacy["count"] == len(legacy["reviews"])
        assert answer["score"] == legacy["score"]
        assert [review["stars"] for review in answer["reviews"]] == [review["stars"] for review in legacy["reviews"]]
        given = sorted((item for item in feedback if item.engineer_id == engineer.id), key=lambda item: item.at, reverse=True)
        assert answer["reviews"][:len(given)] == [
            {"stars": item.stars, "comment": item.comment, "at": item.at, "order_id": item.order_id, "run": item.run, "past": None}
            for item in given
        ]
        assert all(
            review | {"past": None} == {"stars": stars, "comment": "", "at": None, "order_id": None, "run": None, "past": None}
            for review, stars in zip(answer["reviews"][len(given):], reversed(personnel.seed_reviews(engineer)))
        )


def test_the_engineer_card_shows_the_latest_client_reviews_first_then_the_history(runtime, monkeypatch):
    monkeypatch.setitem(
        FEEDBACK,
        "e1",
        [
            {"stars": 5, "comment": "вчера", "at": "2026-10-18T12:00:00+03:00"},
            {"stars": 4, "comment": "сегодня", "at": "2026-10-19T12:00:00+03:00"},
            {"stars": 2, "comment": "позавчера", "at": "2026-10-17T12:00:00+03:00"},
        ],
    )

    answer = view_of(runtime).query("rating", "engineer", {"engineer_id": "e1"})

    assert [review["comment"] for review in answer["reviews"]] == ["сегодня", "вчера", "позавчера", *[""] * 5]


def test_the_engineer_card_names_where_the_rating_comes_from(runtime, monkeypatch):
    monkeypatch.setitem(REVIEWS, "e1", [])
    monkeypatch.setitem(FEEDBACK, "e2", [{"stars": 5, "at": "2026-10-19T12:00:00+03:00"}])
    view = view_of(runtime)

    sources = {
        engineer.id: view.query("rating", "engineer", {"engineer_id": engineer.id})["source"] for engineer in ENGINEERS
    }

    assert sources == {"e1": "none", "e2": "feedback", "e3": "synthetic"}
    assert [view.text(message("rating", f"source.{source}")) for source in ("none", "feedback", "synthetic")] == [
        "Нет отзывов",
        "Отзывы клиентов",
        "Синтетическая история",
    ]


def test_the_card_of_an_engineer_missing_from_the_day_is_refused(runtime):
    with pytest.raises(ValueError) as refused:
        view_of(runtime).query("rating", "engineer", {"engineer_id": "nobody"})

    assert refused.value.args == (message("rating", "unknown-engineer", engineer="nobody"),)


def test_the_day_tiers_follow_the_reviews(runtime):
    assert view_of(runtime).query("rating", "tiers", {}) == {"e1": "lower", "e2": "good", "e3": "excellent"}


def test_without_a_reviews_provider_no_engineer_gets_a_tier(runtime):
    assert view_of(runtime, WITHOUT_REVIEWS).query("rating", "tiers", {}) == {}


def test_quality_priority_prices_each_pair_of_a_good_or_lower_engineer_and_a_planned_order(runtime):
    instance = view_of(runtime, settings=PRIORITY).instance()

    assert {(pair.route, pair.order): dict(pair.price) for pair in instance.pairs} == {
        **{("e1", order_id): {"rating": 6} for order_id in ("o2", "o3", "o4")},
        **{("e2", order_id): {"rating": 5} for order_id in ("o2", "o3", "o4")},
    }


def test_quality_priority_leaves_an_order_of_the_first_tier_to_the_emergency_wait(runtime):
    first_tier = Order(id="o2", point=Point(55.77, 37.60), fields={"priority": "normal", "priority_tier": 1})
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.import", [Put(first_tier)], CLOCK)

    instance = view_of(runtime, settings=PRIORITY).instance()

    assert {pair.order for pair in instance.pairs} == {"o3", "o4"}


@pytest.mark.parametrize(
    ("plugins", "settings"), [(PLUGINS, None), (WITHOUT_REVIEWS, PRIORITY)], ids=["off", "no-reviews"]
)
def test_the_plan_is_left_alone_without_the_priority_or_without_reviews(runtime, plugins, settings):
    instance = view_of(runtime, plugins, settings).instance()

    assert instance.pairs == ()
    assert all(spec.soft_upper is None for spec in instance.orders)


def cost(evaluation):
    return tuple(evaluation.cost.get(tier, 0) for tier in TIERS)


@pytest.mark.parametrize("engineer_id", ["e2", "e3"], ids=["good", "excellent"])
def test_equal_weighted_coverage_prefers_more_visits_by_the_same_rated_engineer(runtime, monkeypatch, engineer_id):
    orders = (
        *(Order(f"c{index}", DEPOT, {"priority_tier": 2, "duration_min": 70}) for index in range(2)),
        *(Order(f"r{index}", DEPOT, {"priority_tier": 3, "duration_min": 30}) for index in range(5)),
    )
    changes = [*(Delete(Order, order.id) for order in ORDERS), *map(Put, orders)]
    changes.extend(Delete(Engineer, engineer.id) for engineer in ENGINEERS if engineer.id != engineer_id)
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.import", changes, CLOCK)
    monkeypatch.setitem(LIMITS, "terms", (RouteWindow(engineer_id, 540, 690),))
    plugins = tuple("toy-order-duration" if plugin == "toy-duration" else plugin for plugin in PLUGINS)
    view = view_of(runtime, (*plugins, "coverage-tiers", "toy-limits"), PRIORITY)

    connections = view.evaluate({engineer_id: ("c0", "c1")})
    repairs = view.evaluate({engineer_id: tuple(f"r{index}" for index in range(5))})

    assert connections.violations == repairs.violations == ()
    assert connections.cost["coverage"] == repairs.cost["coverage"] == 50
    assert cost(repairs) < cost(connections)


def test_rating_never_outweighs_coverage_of_an_order(runtime):
    view = view_of(runtime, SCORED, PRIORITY)
    rest = ("o1", "o2", "o3")
    lower_takes_it = view.evaluate({"e1": ("o4",), "e3": rest})
    excellent_drops_it = view.evaluate({"e3": rest})

    assert lower_takes_it.cost["rating"] == excellent_drops_it.cost["rating"]
    assert cost(lower_takes_it) < cost(excellent_drops_it)


def test_rating_never_outweighs_a_quick_emergency_start(runtime):
    view = view_of(runtime, (*SCORED, "toy-wait"), PRIORITY)
    lower_goes_now = view.evaluate({"e1": ("o1",), "e3": ("o2", "o3", "o4")})
    excellent_goes_last = view.evaluate({"e3": ("o2", "o3", "o4", "o1")})

    assert lower_goes_now.cost["rating"] == excellent_goes_last.cost["rating"] == 0
    assert cost(lower_goes_now) < cost(excellent_goes_last)


def rating_metrics(evaluation):
    return {metric.key: metric.value for metric in evaluation.metrics if metric.key.startswith("rating.")}


def test_the_plan_counts_visits_by_engineer_class_and_averages_the_score_per_visit(runtime):
    evaluation = view_of(runtime).evaluate({"e1": ("o1", "o2"), "e3": ("o3", "o4")})

    assert rating_metrics(evaluation) == {
        "rating.excellent": 2,
        "rating.good": 0,
        "rating.lower": 2,
        "rating.average": 4.15,
        "rating.unrated": 0.0,
        "rating.reviews-used": 25,
    }


def test_a_middle_class_visit_count_has_no_better_direction(runtime):
    evaluation = view_of(runtime).evaluate({"e3": ("o1",)})

    assert {metric.key: metric.better for metric in evaluation.metrics if metric.key.startswith("rating.")} == {
        "rating.excellent": "higher",
        "rating.good": None,
        "rating.lower": None,
        "rating.average": "higher",
        "rating.unrated": "lower",
        "rating.reviews-used": None,
    }


def test_the_plan_counts_a_done_visit_of_an_engineer_removed_in_a_draft(runtime):
    facts = [Put(StatusFact("e1", "o2", status, at_s)) for status, at_s in (("started", 32400), ("finished", 34200))]
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.facts", facts, CLOCK)
    params = day.params_for(runtime, (Layer(name="plan", plugins=PLUGINS),))
    view = open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, 36000), params)

    evaluation = view.evaluate({"e3": ("o1",)}, [Delete(Engineer, "e1")])

    assert rating_metrics(evaluation) == {
        "rating.excellent": 1,
        "rating.good": 0,
        "rating.lower": 1,
        "rating.average": 4.15,
        "rating.unrated": 0.0,
        "rating.reviews-used": 25,
    }


@pytest.mark.parametrize(
    "answer",
    [{"items": [5, 5]}, [5, 5], ["5"], 5, "five", [{"stars": "many"}], [{"stars": 6}]],
    ids=["object", "numbers", "strings", "number", "string", "unrated", "out-of-scale"],
)
def test_reviews_of_another_shape_count_as_no_reviews(runtime, monkeypatch, answer):
    monkeypatch.setitem(ODD, "answer", answer)

    evaluation = view_of(runtime, ODD_REVIEWS).evaluate({"e3": ("o1",)})

    assert rating_metrics(evaluation) == {
        "rating.excellent": 0,
        "rating.good": 0,
        "rating.lower": 1,
        "rating.average": 4.0,
        "rating.unrated": 1.0,
        "rating.reviews-used": 0,
    }


def test_without_reviews_the_plan_has_no_rating_metrics(runtime):
    evaluation = view_of(runtime, WITHOUT_REVIEWS).evaluate({"e1": ("o1", "o2"), "e3": ("o3", "o4")})

    assert rating_metrics(evaluation) == {}


def rating_lines(view):
    lines = view.explain(view.evaluate({"e3": ("o1", "o3"), "e2": ("o2",)}))
    tier = [line for line in lines if line.message.key == "rating.explain.tier"]
    return {(line.order_id, line.engineer_id): view.text(line.message) for line in tier}


def test_with_quality_priority_the_card_of_a_planned_order_names_the_class_of_its_engineer(runtime):
    after = "После покрытия аварий и заявок учитываются класс рейтинга, число занятых инженеров и пробег."

    assert rating_lines(view_of(runtime, settings=PRIORITY)) == {
        ("o3", "e3"): f"Приоритет качества: класс «отличный», R=4.8, оценок: 20. {after}",
        ("o2", "e2"): f"Приоритет качества: класс «хороший», R=4.4, оценок: 20. {after}",
    }


def test_without_quality_priority_the_order_card_has_no_class_line(runtime):
    assert rating_lines(view_of(runtime)) == {}


def explained(view, evaluation):
    return {(line.order_id, line.engineer_id) for line in view.explain(evaluation) if line.topic == "rating"}


def test_the_order_card_rates_a_reserve_engineer_who_came_as_a_draft_change(runtime):
    view = view_of(runtime, SCORED, PRIORITY)
    reserve = Engineer(id="R-e3-X001", name="Резерв", mode="car")

    assert explained(view, view.evaluate({reserve.id: ("o2",)}, [Put(reserve)])) == {("o2", reserve.id)}


def test_the_order_card_skips_an_empty_route_of_an_engineer_missing_from_the_day(runtime):
    view = view_of(runtime, SCORED, PRIORITY)

    assert explained(view, view.evaluate({"ghost": (), "e3": ("o2",)})) == {("o2", "e3")}


@pytest.mark.parametrize(
    ("settings", "routes"),
    [({}, {"e1": ("o1", "o2", "o3", "o4")}), (PRIORITY, {"e1": ("o1",), "e3": ("o2", "o3", "o4")})],
    ids=["off", "priority"],
)
def test_the_deployed_plugin_steers_the_planned_orders_of_a_day_to_the_excellent_engineer(runtime, settings, routes):
    params = day.params_for(runtime, (Layer(name="plan", settings=settings),))
    outcome = day.compute(runtime, day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params))

    assert runtime.registry(params.plugins).statuses["rating"].enabled
    assert {engineer: orders for engineer, orders in outcome.plan.routes.items() if orders} == routes
    assert outcome.evaluation.unassigned == ()


def test_priority_steers_with_the_six_deployer_tiers(runtime_for):
    runtime = runtime_for(loader.deployer_layer().settings["kernel"]["tiers"])
    params = day.params_for(runtime, (Layer(name="plan", settings=PRIORITY),))
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params)
    plan = day.commit(runtime, request, day.compute(runtime, request))

    card = read.answer(runtime, DISPATCHER, "kernel.card", {"day_id": DAY.id, "plan_id": plan.id, "order_id": "o2"})

    assert not [note for note in plan.notes if note.key in DROPPED and note.params.get("plugin") == "rating"]
    assert "rating.explain.tier" in {line.message.key for line in card.explanations}


def test_without_the_rating_tier_a_draft_card_has_no_class_line(runtime_for):
    assert rating_lines(view_of(runtime_for(STRICT), settings=PRIORITY)) == {}


@pytest.mark.parametrize(
    ("tiers", "deployed", "takers", "noted"),
    [
        (TIERS, DEPLOYED, {"e1", "e3"}, set()),
        (STRICT, DEPLOYED, {"e1"}, {"kernel.tier.plugin"}),
        (TIERS, PLAIN, {"e1"}, {"kernel.engine.dropped"}),
    ],
    ids=["kept", "decision-30-tiers", "engine-without-pair-price"],
)
def test_the_order_card_names_the_class_only_when_the_kernel_kept_the_quality_priority(
    runtime_for, tiers, deployed, takers, noted
):
    runtime = runtime_for(tiers, deployed)
    params = day.params_for(runtime, (Layer(name="plan", settings=PRIORITY),))
    outcome = day.compute(runtime, day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params))
    view = open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, 0), params, outcome.plan)

    assert {engineer for engineer, orders in outcome.plan.routes.items() if orders} == takers
    assert {note.key for note in outcome.plan.notes if note.params.get("plugin") == "rating"} == noted
    assert explained(view, outcome.evaluation) == (
        set() if noted else {("o1", "e1"), ("o2", "e3"), ("o3", "e3"), ("o4", "e3")}
    )


def tier_rows(runtime, plan):
    card = read.answer(runtime, DISPATCHER, "kernel.card", {"day_id": DAY.id, "plan_id": plan.id, "order_id": "o2"})
    return {
        (line.order_id, line.engineer_id): line.message.params
        for line in card.explanations
        if line.message.key == "rating.explain.tier"
    }


def test_shown_plan_keeps_its_rating_version(runtime, monkeypatch):
    plugins = (
        *(("toy-start-without-e3" if plugin == "toy-start" else plugin) for plugin in PLUGINS),
        "toy-cheapest",
    )
    params = day.params_for(runtime, (Layer(name="plan", plugins=plugins, settings=PRIORITY),))
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params)
    p0 = day.commit(runtime, request, day.compute(runtime, request))
    before = read.answer(runtime, DISPATCHER, "kernel.plan", {"day_id": DAY.id, "plan_id": p0.id})
    old = tier_rows(runtime, p0)
    monkeypatch.setitem(
        FEEDBACK, "e2", [{"stars": 5, "at": f"2026-10-{index + 1:02d}T12:00:00+03:00"} for index in range(30)]
    )

    after = read.answer(runtime, DISPATCHER, "kernel.plan", {"day_id": DAY.id, "plan_id": p0.id})
    p1 = day.commit(runtime, request, day.compute(runtime, request))

    assert old == {("o2", "e2"): {"tier": "good", "score": 4.4, "count": 20}}
    assert tier_rows(runtime, p0) == old
    assert (after.metrics, after.instance_hash) == (before.metrics, before.instance_hash)
    assert tier_rows(runtime, p1) == {("o2", "e2"): {"tier": "excellent", "score": 4.73, "count": 50}}
    assert p1.instance_id != p0.instance_id


def test_a_new_draft_reserve_keeps_its_rating_version_after_feedback(runtime, monkeypatch):
    reserve = Engineer("R-e3-X001", "Резерв", "car")
    monkeypatch.setitem(REVIEWS, reserve.id, [5] * 20)
    view = view_of(runtime, DEPLOYED, PRIORITY)
    outcome = day.make_attempt(view, time.monotonic() + 10)((Put(reserve),))
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=view.params)
    plan = day.commit(runtime, request, outcome)
    before = tier_rows(runtime, plan)
    monkeypatch.setitem(FEEDBACK, reserve.id, [{"stars": 1, "at": CLOCK}] * 30)

    after = tier_rows(runtime, plan)

    assert before == {("o2", reserve.id): {"tier": "excellent", "score": 4.8, "count": 20}}
    assert after == before
    used = runtime.store.records(DAY.id, plan.id).get(Used, plan.id)
    assert used.ratings[reserve.id] == ("excellent", 4.8, 20)


def versions(runtime, settings):
    plugins = (
        *(("toy-start-without-e3" if plugin == "toy-start" else plugin) for plugin in PLUGINS),
        "toy-cheapest",
    )
    params = day.params_for(runtime, (Layer(name="plan", plugins=plugins, settings=settings),))
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params)
    plan = day.commit(runtime, request, day.compute(runtime, request))
    puts = (change.record for change in runtime.store.layer(plan.id) if isinstance(change, Put))
    return plan.id, [record.id for record in puts if isinstance(record, Used)]


def test_only_a_plan_with_the_quality_priority_keeps_its_rating_version(runtime):
    steered_id, steered = versions(runtime, PRIORITY)
    _, plain = versions(runtime, {})

    assert (steered, plain) == ([steered_id], [])


def test_metrics_count_unrated_share_and_reviews_used(runtime, monkeypatch):
    monkeypatch.setitem(REVIEWS, "e1", [])

    evaluation = view_of(runtime).evaluate({"e1": ("o1",), "e3": ("o2", "o3", "o4")})

    assert {
        key: value
        for key, value in rating_metrics(evaluation).items()
        if key in ("rating.unrated", "rating.reviews-used")
    } == {
        "rating.unrated": 0.25,
        "rating.reviews-used": 20,
    }


@pytest.mark.parametrize(
    ("terms", "order_id", "reason"),
    [
        ((Allowed("o2", frozenset({"e1", "e2"})),), "o2", "skill"),
        ((Demand("o2", "cable", 2), Capacity("e2", "cable", 2), Capacity("e3", "cable", 1)), "o2", "materials"),
        ((OrderWindow("o2", 540, 600), RouteWindow("e3", 700, 1000)), "o2", "shift"),
        ((), "o1", "emergency"),
        ((), "o2", "window"),
    ],
    ids=["skill", "materials", "shift", "emergency", "window"],
)
def test_choice_below_top_tier_names_the_reason(runtime, monkeypatch, terms, order_id, reason):
    monkeypatch.setitem(LIMITS, "terms", terms)
    view = view_of(runtime, (*PLUGINS, "toy-limits"), PRIORITY)
    rest = tuple(order for order in ("o1", "o2", "o3", "o4") if order != order_id)

    lines = view.explain(view.evaluate({"e2": (order_id,), "e3": rest}))
    below = {(line.order_id, line.engineer_id, line.message.key) for line in lines if ".below." in line.message.key}

    assert below == {(order_id, "e2", f"rating.below.{reason}")}
    assert "«отличный»" in view.text(next(line.message for line in lines if ".below." in line.message.key))


def test_without_quality_priority_no_order_gets_a_below_line(runtime):
    view = view_of(runtime)

    lines = view.explain(view.evaluate({"e2": ("o2",), "e1": ("o1",)}))

    assert not [line for line in lines if ".below." in line.message.key]


def below_lines(view, routes, changes=()):
    lines = view.explain(view.evaluate(routes, changes))
    return {(line.order_id, line.engineer_id, line.message.key) for line in lines if ".below." in line.message.key}


def test_the_reason_below_the_top_tier_is_one_that_closes_every_top_engineer(runtime, monkeypatch):
    monkeypatch.setitem(REVIEWS, "e1", [5] * 20)
    window = (OrderWindow("o2", 540, 600), RouteWindow("e1", 700, 1000), RouteWindow("e3", 700, 1000))
    monkeypatch.setitem(LIMITS, "terms", (Allowed("o2", frozenset({"e2", "e3"})), *window))
    view = view_of(runtime, (*PLUGINS, "toy-limits"), PRIORITY)

    assert below_lines(view, {"e2": ("o2",)}) == {("o2", "e2", "rating.below.shift")}


def test_an_idle_top_engineer_is_not_called_busy_in_the_order_window(runtime):
    view = view_of(runtime, settings=PRIORITY)

    assert below_lines(view, {"e2": ("o2",)}) == set()
    assert below_lines(view, {"e2": ("o2",), "e3": ("o3",)}) == {("o2", "e2", "rating.below.window")}


def test_a_draft_engineer_above_the_top_tier_of_the_day_gets_no_below_line(runtime, monkeypatch):
    monkeypatch.setitem(REVIEWS, "e3", [5] * 10 + [4] * 10)
    monkeypatch.setitem(REVIEWS, "X", [5] * 20)
    view = view_of(runtime, settings=PRIORITY)
    draft = Engineer(id="X", name="Резерв", mode="car")

    assert below_lines(view, {"X": ("o2",), "e2": ("o3",), "e3": ("o4",)}, [Put(draft)]) == set()


def test_a_top_engineer_left_out_of_the_calculation_does_not_set_the_top_tier(runtime):
    plugins = tuple("toy-start-without-e3" if plugin == "toy-start" else plugin for plugin in PLUGINS)
    view = view_of(runtime, plugins, PRIORITY)

    assert below_lines(view, {"e2": ("o2",), "e1": ("o3",)}) == {("o3", "e1", "rating.below.window")}


def test_the_order_card_asks_for_the_reviews_of_each_engineer_once(runtime, monkeypatch):
    view = view_of(runtime, settings=PRIORITY)
    evaluation = view.evaluate({"e2": ("o2",), "e3": ("o1", "o3", "o4")})
    monkeypatch.setitem(ASKED, "ids", [])

    view.explain(evaluation)

    assert sorted(ASKED["ids"]) == ["e1", "e2", "e3"]


@pytest.mark.parametrize(
    ("terms", "text"),
    [
        ((Allowed("o2", frozenset({"e1", "e2"})),), "Инженеры класса «отличный» не допущены к этой заявке."),
        (
            (
                Demand("o2", "emergency-reserve", 30),
                Capacity("e2", "emergency-reserve", 30),
                Capacity("e3", "emergency-reserve", 10),
            ),
            "Инженерам класса «отличный» не хватает запаса или лимита работ на эту заявку.",
        ),
    ],
    ids=["crew-or-reserve-or-skill", "work-limit-or-stock"],
)
def test_a_top_engineer_kept_off_the_order_is_not_blamed_on_a_cause_the_instance_does_not_hold(
    runtime, monkeypatch, terms, text
):
    monkeypatch.setitem(LIMITS, "terms", terms)
    view = view_of(runtime, (*PLUGINS, "toy-limits"), PRIORITY)

    lines = view.explain(view.evaluate({"e2": ("o2",), "e3": ("o1", "o3", "o4")}))

    assert [view.text(line.message) for line in lines if ".below." in line.message.key] == [text]
