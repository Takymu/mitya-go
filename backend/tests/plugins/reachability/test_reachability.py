import sys
from functools import cache
from typing import Any

import pytest
from planner.kernel.api import Query, StartPoint, query_spec
from planner.kernel.changes import Actor, Put
from planner.kernel.messages import message
from planner.kernel.records import Day, Engineer, Event, Order, Plan, Point, PositionFact, StatusFact
from planner.kernel.runtime import commands, day, loader
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime, RuntimeView, open_view
from planner.kernel.settings import Layer
from planner.kernel.terms import Allowed, OrderWindow, RouteWindow, SyncVisit
from planner.plugins.reachability.candidates import NEAREST, TRIALS

from tests.kernel.runtime.test_end_to_end import TOYS, StraightLine, metres, module
from tests.plugins.rating.test_rating import MINE, ReviewsArgs

DAY = Day(id="d1", date="2026-10-19")
CLOCK = "2026-10-19T08:00:00+03:00"
DISPATCHER = Actor(kind="session", id="s1")
DEPOT = {"lat": 55.75, "lon": 37.60}
ENGINEERS = tuple(
    Engineer(id=engineer_id, name=name, mode="car", fields={"start": DEPOT})
    for engineer_id, name in (("e1", "Иванов"), ("e2", "Петров"), ("e3", "Сидоров"))
)
ORDERS = (
    Order(id="o1", point=Point(55.76, 37.62), fields={"engineers": ["e1", "e2"]}),
    Order(id="o2", point=Point(55.77, 37.60)),
    Order(id="o3", point=Point(55.75, 37.63)),
    Order(id="o4", point=Point(55.95, 37.60)),
)
ROUTES = {"e1": ("o1", "o2"), "e2": ("o3",)}


def place(engineer, view):
    """Заглушка start-point: старт из поля start инженера с готовностью в 9:00, без поля молчит."""
    start = engineer.fields.get("start")
    return StartPoint(Point(**start), ready_at=540) if start else None


def rules(view, nodes):
    """Заглушка правил: окно заявки, допустимые инженеры и две бригады из полей заявки, смена из полей инженера."""
    for order_id in nodes.order_node:
        fields = view.get(Order, order_id).fields
        if "window" in fields:
            yield OrderWindow(order_id, *fields["window"])
        if "engineers" in fields:
            yield Allowed(order_id, frozenset(fields["engineers"]))
        if "sync" in fields:
            yield SyncVisit(order_id, fields["sync"])
    for engineer_id in nodes.start_node:
        if "shift" in (fields := view.get(Engineer, engineer_id).fields):
            yield RouteWindow(engineer_id, *fields["shift"])


ODD_RATING = {"answer": lambda: None}


def odd_rating(api):
    """Заглушка rating: запрос engineer отвечает тем, что лежит в ODD_RATING."""
    api.add("queries", Query(lambda args, view: ODD_RATING["answer"](), ReviewsArgs, Any), key="engineer")


STUBS = (
    module("toy-place", lambda api: api.add("start-point", place), provides=("start-point",)),
    module("toy-rules", lambda api: api.add("constraints", rules)),
    module("toy-odd-rating", odd_rating, provides=("rating",), queries={"engineer": query_spec(ReviewsArgs, Any)}),
)
PLUGINS = ("toy-place", "toy-travel", "toy-duration", "toy-rules", "reachability")
RATED = (*PLUGINS, "toy-reviews", "rating")


def make_runtime(tmp_path, monkeypatch, orders=ORDERS, routes=ROUTES, plugins=PLUGINS):
    """Исполнение базы с плагином из пакета и заглушками; день, инженеры, заявки и план p1 уже в хранилище."""
    for plugin in (*TOYS, *STUBS, *MINE):
        monkeypatch.setitem(sys.modules, plugin.__name__, plugin)
    deployer = Layer(name="deployer", plugins=plugins)
    registry = cache(lambda plugins: loader.load(plugins, deployer, tmp_path / "data", tmp_path / "cache"))
    store = open_store(tmp_path / "store", registry(plugins).record_types())
    runtime = Runtime(store=store, registry=registry, deployer=deployer, clock=lambda: CLOCK)
    params = day.params_for(runtime, (Layer(name="plan", plugins=plugins),))
    plan = Plan(id="p1", day_id=DAY.id, version=1, routes=routes, params=params)
    records = [Put(DAY), *map(Put, ENGINEERS), *map(Put, orders), Put(plan)]
    store.apply(DAY.id, DISPATCHER, "kernel.import", records, CLOCK)
    return runtime


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    return make_runtime(tmp_path, monkeypatch)


def ask(runtime, name, **args):
    """Запрос reachability.<name> к плану p1 через исполнение базы, как из интерфейса."""
    return commands.ask(runtime, f"reachability.{name}", {"plan_id": "p1", **args}, DISPATCHER)


def dumped(found):
    """Сообщение в том виде, в каком его отдаёт запрос."""
    return found.model_dump(mode="json")


def test_reachability_exposes_its_frontend(runtime):
    assert runtime.registry(PLUGINS).statuses["reachability"].manifest.frontend is True


def test_each_engineer_gets_the_cheapest_insertion_and_the_donor_saving(runtime):
    moved, own, blocked = ask(runtime, "candidates", order_id="o1")

    assert moved == {
        "engineer_id": "e2",
        "feasible": True,
        "reason": None,
        "cause": None,
        "position": 0,
        "arrive": 544,
        "start": 544,
        "added_m": 1065,
        "added_min": 33,
        "donor_removed_m": 1138,
        "total_delta_m": -73,
        "shifted": [
            {"order_id": "o2", "from_start": 578, "to_start": 545},
            {"order_id": "o3", "from_start": 544, "to_start": 577},
        ],
        "preview": {"e2": ["o1", "o3"], "e1": ["o2"]},
        "rating": None,
    }
    assert (own["engineer_id"], own["total_delta_m"], own["added_min"], own["shifted"], own["preview"]) == (
        "e1",
        0,
        33,
        [],
        {"e1": ["o1", "o2"]},
    )
    assert (blocked["engineer_id"], blocked["feasible"], blocked["added_min"], blocked["donor_removed_m"]) == (
        "e3",
        False,
        None,
        1138,
    )
    assert blocked["reason"] == dumped(message("kernel", "violation.allowed", order_id="o1", engineer_id="e3"))


def test_an_insertion_into_a_slack_route_adds_the_extra_travel_and_the_visit(runtime):
    rows = {row["engineer_id"]: row for row in ask(runtime, "candidates", order_id="o1")}

    assert rows["e2"]["added_min"] == 33


def test_an_insertion_that_only_fills_waiting_time_adds_less(tmp_path, monkeypatch):
    waited = tuple(
        Order(order.id, order.point, {"window": [600, 700]}) if order.id == "o2" else order
        for order in ORDERS
    )
    runtime = make_runtime(tmp_path, monkeypatch, waited)

    rows = {row["engineer_id"]: row for row in ask(runtime, "candidates", order_id="o3")}

    assert rows["e1"]["added_min"] == 11


def test_an_idle_engineer_counts_the_working_span_of_his_first_route(tmp_path, monkeypatch):
    added = Order("o5", Point(55.76, 37.62), {"engineers": ["e3"]})
    runtime = make_runtime(tmp_path, monkeypatch, (*ORDERS, added), ROUTES)

    rows = {row["engineer_id"]: row for row in ask(runtime, "candidates", order_id="o5")}

    assert rows["e3"]["feasible"]
    assert rows["e3"]["added_min"] == 34


def test_an_infeasible_insertion_has_no_time_delta(runtime):
    rows = {row["engineer_id"]: row for row in ask(runtime, "candidates", order_id="o1")}

    assert rows["e3"]["added_min"] is None


def late(order_id, start, late_min):
    """Нарушение окна заявки от валидатора базы."""
    return message("kernel", "violation.order-window", order_id=order_id, start=start, late_min=late_min)


@pytest.mark.parametrize(
    ("plugins", "expected"),
    [
        (
            RATED,
            {
                "e1": {"tier": "lower", "score": 3.5, "count": 5},
                "e2": {"tier": "good", "score": 4.4, "count": 20},
                "e3": {"tier": "excellent", "score": 4.8, "count": 20},
            },
        ),
        (
            tuple(plugin for plugin in RATED if plugin != "toy-reviews"),
            {key: {"tier": "lower", "score": 4.0, "count": 0} for key in ("e1", "e2", "e3")},
        ),
        (PLUGINS, dict.fromkeys(("e1", "e2", "e3"))),
    ],
    ids=["reviews", "no-reviews", "no-rating"],
)
def test_candidates_carry_rating_tier_score_and_review_count(tmp_path, monkeypatch, plugins, expected):
    runtime = make_runtime(tmp_path, monkeypatch, plugins=plugins)

    rows = ask(runtime, "candidates", order_id="o1")

    assert {row["engineer_id"]: row["rating"] for row in rows} == expected


def refused():
    raise ValueError(message("toy-odd-rating", "broken"))


@pytest.mark.parametrize("answer", [lambda: {"tier": "good"}, refused], ids=["other-shape", "refused"])
def test_an_odd_or_refused_rating_answer_leaves_the_rating_empty(tmp_path, monkeypatch, answer):
    monkeypatch.setitem(ODD_RATING, "answer", answer)
    runtime = make_runtime(tmp_path, monkeypatch, plugins=(*PLUGINS, "toy-odd-rating"))

    rows = ask(runtime, "candidates", order_id="o1")

    assert {row["engineer_id"]: row["rating"] for row in rows} == dict.fromkeys(("e1", "e2", "e3"))


def test_a_refusal_names_the_order_window_or_the_visit_the_insertion_would_push(tmp_path, monkeypatch):
    tight = {
        "o1": {"engineers": ["e1", "e2"], "window": [540, 560]},
        "o3": {"window": [540, 545]},
        "o4": {"window": [540, 560]},
    }
    orders = tuple(Order(order.id, order.point, tight.get(order.id, order.fields)) for order in ORDERS)
    runtime = make_runtime(tmp_path, monkeypatch, orders)

    rows = {row["engineer_id"]: row for row in ask(runtime, "candidates", order_id="o1")}
    far = {row["engineer_id"]: row for row in ask(runtime, "candidates", order_id="o4")}

    assert rows["e1"]["feasible"] and not rows["e2"]["feasible"]
    assert rows["e2"]["reason"] == dumped(message("reachability", "pushes", order_id="o3"))
    assert rows["e2"]["cause"] == dumped(late("o3", start=577, late_min=32))
    assert far["e3"]["reason"] == dumped(late("o4", start=585, late_min=25))
    assert far["e3"]["cause"] is None


def test_a_started_visit_stays_and_an_unavailable_engineer_takes_nothing(runtime):
    gone = Event(id="ev1", at=500, kind="engineer-unavailable", data={"engineer_id": "e2"})
    departed = StatusFact("e1", "o1", "departed", 540 * 60)
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.event", [Put(gone), Put(departed)], CLOCK)

    started = ask(runtime, "candidates", order_id="o1", at=550)
    open_order = {row["engineer_id"]: row for row in ask(runtime, "candidates", order_id="o3", at=550)}

    assert {row["reason"]["key"] for row in started} == {"reachability.locked"}
    assert open_order["e2"]["reason"] == dumped(message("reachability", "unavailable"))
    assert open_order["e1"]["feasible"] and open_order["e1"]["position"] == 1


def test_visits_done_out_of_plan_order_or_by_another_engineer_do_not_block_the_engineer(runtime):
    facts = (
        StatusFact("e1", "o2", "departed", 540 * 60),
        StatusFact("e1", "o2", "finished", 560 * 60),
        StatusFact("e1", "o1", "departed", 561 * 60),
        StatusFact("e1", "o1", "finished", 580 * 60),
    )
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.fact", list(map(Put, facts)), CLOCK)

    swapped = {row["engineer_id"]: row for row in ask(runtime, "candidates", order_id="o4", at=590)}

    assert (swapped["e1"]["feasible"], swapped["e1"]["position"]) == (True, 2)
    assert swapped["e1"]["preview"] == {"e1": ["o2", "o1", "o4"]}


def test_a_planned_visit_taken_by_another_engineer_does_not_block_either_of_them(runtime):
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.fact", [Put(StatusFact("e2", "o2", "departed", 540 * 60))], CLOCK)

    rows = {row["engineer_id"]: row for row in ask(runtime, "candidates", order_id="o3", at=550)}

    assert rows["e1"]["feasible"] and rows["e2"]["feasible"]
    assert rows["e2"]["preview"] == {"e2": ["o2", "o3"]}


def test_a_two_crew_order_moves_only_the_donor_crew_with_or_without_a_cached_schedule(tmp_path, monkeypatch):
    joint = tuple(Order(order.id, order.point, {"sync": 60}) if order.id == "o1" else order for order in ORDERS)
    runtime = make_runtime(tmp_path, monkeypatch, joint, {"e1": ("o1", "o2"), "e2": ("o1", "o3")})

    fresh = ask(runtime, "candidates", order_id="o1")
    plan = runtime.store.records(DAY.id).get(Plan, "p1")
    view = open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, 480 * 60), plan.params, plan)
    runtime.store.cache(plan.id, plan.version, view.evaluate(plan.routes))
    cached = ask(runtime, "candidates", order_id="o1")
    rows = {row["engineer_id"]: row for row in fresh}

    assert cached == fresh
    assert rows["e1"]["feasible"] and rows["e1"]["total_delta_m"] == 0
    assert rows["e3"]["feasible"] and rows["e3"]["preview"] == {"e3": ["o1"], "e1": ["o2"]}
    assert rows["e2"]["reason"] == dumped(message("kernel", "violation.sync-visit", order_id="o1", gap_min=60))


def matrices(runtime, monkeypatch, order_id):
    """Сколько матриц времени в пути строит один запрос кандидатов: столько раз база собирает день."""
    calls, build = [], StraightLine.matrix

    def counted(self, points, view):
        calls.append(len(points))
        return build(self, points, view)

    monkeypatch.setattr(StraightLine, "matrix", counted)
    ask(runtime, "candidates", order_id=order_id)
    monkeypatch.setattr(StraightLine, "matrix", build)
    return len(calls)


def test_a_candidates_query_costs_the_same_on_a_long_route_as_on_a_short_one(tmp_path, monkeypatch):
    closed = Order("o4", ORDERS[3].point, {"window": [540, 545]})
    unreachable = (*ORDERS[:3], closed)
    extra = tuple(Order(id=f"x{index}", point=Point(55.70 + index / 1000, 37.55)) for index in range(10))
    longer = {**ROUTES, "e1": ("o1", "o2", *(item.id for item in extra))}
    short = make_runtime(tmp_path / "short", monkeypatch, unreachable)
    long = make_runtime(tmp_path / "long", monkeypatch, (*unreachable, *extra), longer)

    assert matrices(long, monkeypatch, "o4") == matrices(short, monkeypatch, "o4")


def test_a_large_crew_checks_only_the_nearest_engineers_with_the_validator(runtime, monkeypatch):
    crowd = tuple(
        Engineer(
            id=f"c{index:03d}",
            name=f"Инженер {index}",
            mode="car",
            fields={"start": {"lat": 55.75 - index / 500, "lon": 37.60}},
        )
        for index in range(117)
    )
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.import", list(map(Put, crowd)), CLOCK)
    probed, evaluate = [], RuntimeView.evaluate

    def counted(self, routes, changes=(), only=None):
        if only is not None:
            probed.append(frozenset(only))
        return evaluate(self, routes, changes, only)

    monkeypatch.setattr(RuntimeView, "evaluate", counted)
    rows = {row["engineer_id"]: row for row in ask(runtime, "candidates", order_id="o2")}
    engineers = {engineer_id for only in probed for engineer_id in only}

    assert len(rows) == 120
    assert len(probed) <= NEAREST * TRIALS
    assert len(engineers) <= NEAREST
    assert {"e1", "e2", "e3", "c000"} <= engineers and "c116" not in engineers
    assert rows["c116"]["reason"] == dumped(message("reachability", "farther"))
    assert rows["c000"]["feasible"] and rows["e2"]["feasible"]


def test_the_zone_holds_the_orders_reachable_within_the_free_time_and_its_border(runtime):
    zone = ask(runtime, "reach", engineer_id="e1")
    depot = Point(**DEPOT)

    assert zone["title"] == dumped(message("reachability", "zone", name="Иванов", minutes=30))
    assert (zone["origin"]["lat"], zone["origin"]["lon"], zone["since"]) == (55.75, 37.60, 540)
    assert zone["orders"] == [
        {"order_id": "o1", "minutes": 4},
        {"order_id": "o3", "minutes": 4},
        {"order_id": "o2", "minutes": 5},
    ]
    assert len(zone["isochrone"]) == 16
    assert all(14_000 < metres(depot, Point(lat, lon)) <= 15_000 for lat, lon in zone["isochrone"])


def test_an_engineer_on_the_road_is_measured_from_his_last_mark_with_the_given_free_time(runtime):
    mark = PositionFact("e1", 600 * 60, Point(55.95, 37.61))
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.fact", [Put(mark)], CLOCK)

    zone = ask(runtime, "reach", engineer_id="e1", budget_min=5, at=610)

    assert (zone["origin"]["lat"], zone["origin"]["lon"], zone["since"]) == (55.95, 37.61, 610)
    assert zone["orders"] == [{"order_id": "o4", "minutes": 2}]
    assert all(metres(Point(55.95, 37.61), Point(lat, lon)) <= 2_500 for lat, lon in zone["isochrone"])


def test_the_zone_departs_when_the_validator_starts_the_route(runtime):
    late = Engineer(id="e1", name="Иванов", mode="car", fields={"start": DEPOT, "shift": [600, 1080]})
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.import", [Put(late)], CLOCK)

    zone = ask(runtime, "reach", engineer_id="e1", at=480)

    assert zone["since"] == 600


def test_without_a_zone_the_answer_tells_why(runtime):
    walker = Engineer(id="e8", name="Орлов", mode="bike", fields={"start": DEPOT})
    homeless = Engineer(id="e9", name="Козлов", mode="car")
    gone = Event(id="ev1", at=500, kind="engineer-unavailable", data={"engineer_id": "e2"})
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.event", [Put(walker), Put(homeless), Put(gone)], CLOCK)

    reasons = {
        engineer_id: ask(runtime, "reach", engineer_id=engineer_id, at=510)["reason"]
        for engineer_id in ("e2", "e8", "e9")
    }

    assert reasons == {
        "e2": dumped(message("reachability", "unavailable")),
        "e8": dumped(message("reachability", "no-travel", mode="bike")),
        "e9": dumped(message("reachability", "no-start")),
    }


def test_unknown_ids_are_refused_with_a_reason(runtime):
    lost = ask(runtime, "reach", engineer_id="e7")
    missing = ask(runtime, "candidates", order_id="o7")

    assert lost.reasons == (message("reachability", "no-engineer", engineer_id="e7"),)
    assert missing.reasons == (message("reachability", "no-order", order_id="o7"),)


def test_a_small_day_runs_through_the_kernel_and_another_plugin_asks_by_capability(runtime):
    params = day.params_for(runtime, (Layer(name="plan", plugins=(*PLUGINS, "toy-coverage", "toy-engine")),))
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params)
    plan = day.commit(runtime, request, day.compute(runtime, request))
    day.select(runtime, DISPATCHER, plan.id)
    view = open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, 480 * 60), params, plan)

    rows = view.query("reachability", "candidates", {"order_id": "o2"})
    zone = view.query("reachability", "reach", {"engineer_id": "e2"})

    assert plan.routes == {"e1": ("o1", "o4"), "e2": ("o2",), "e3": ("o3",)}
    assert [(row["engineer_id"], row["position"], row["total_delta_m"]) for row in rows] == [
        ("e1", 1, 531 - 2220),
        ("e2", 0, 0),
        ("e3", 1, 2916 - 2220),
    ]
    assert [item["order_id"] for item in zone["orders"]] == ["o1", "o3", "o2"]


def test_the_plugin_stays_off_without_travel_times(runtime):
    status = runtime.registry(("toy-place", "toy-duration", "reachability")).statuses["reachability"]

    assert not status.enabled
    assert status.reasons == (message("kernel", "plugin.requires", plugin="reachability", capability="travel-time"),)
