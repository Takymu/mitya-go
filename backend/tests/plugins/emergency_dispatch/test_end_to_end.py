"""Аварийный выезд через настоящее ядро: загрузчик с конфигом деплойера, хранилище, расчёт, принятие и выбор."""

import sys
from dataclasses import dataclass, replace
from functools import cache

import pytest
from planner.kernel.changes import Actor, Put
from planner.kernel.messages import message
from planner.kernel.records import (
    ENGINEER_DELAYED,
    ORDER_ADDED,
    Day,
    Engineer,
    Event,
    Order,
    Point,
    PositionFact,
    StatusFact,
)
from planner.kernel.runtime import day, loader
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime, open_view
from planner.kernel.settings import Layer
from planner.kernel.terms import Allowed, DistancePrice, DropPrice
from planner.kernel.vocabulary import Solution, Supports
from planner.plugins.emergency_dispatch import Dispatch
from planner.plugins.emergency_dispatch.dispatch import detour
from planner.plugins.emergency_dispatch.order import URGENT_ORDER

from tests.kernel.runtime.test_end_to_end import DEPOT, TOYS, module

DAY = Day(id="d1", date="2026-10-19")
CLOCK = "2026-10-19T08:00:00+03:00"
DISPATCHER = Actor(kind="session", id="s1")
ORDERS = tuple(Order(id=f"o{index}", point=Point(55.75 + index / 100, 37.60)) for index in range(1, 9))
ENGINEERS = (Engineer(id="e1", name="Иванов", mode="car"), Engineer(id="e2", name="Петров", mode="car"))
SOS = Order(id="SOS", point=DEPOT, fields={"priority": "urgent"})
FEATURES = frozenset({"route-window", "allowed", "drop-price", "distance-price", "first-visit", "initial-solution"})
BASE = ("toy-start", "toy-travel", "toy-duration", "toy-cost")
CALL = {"lat": 55.75, "lon": 37.60, "address": "У базы", "window_start": 540, "window_end": 1200, "duration_min": 30}


@dataclass(frozen=True)
class Seeded:
    """Движок для теста: стартовое решение как есть, остальные заявки в конец самого короткого маршрута."""

    def solve(self, instance, progress, view):
        routes = {spec.id: list(instance.initial.get(spec.id, ())) for spec in instance.routes}
        placed = {order_id for orders in routes.values() for order_id in orders}
        for spec in instance.orders:
            if spec.id not in placed and spec.allowed != ():
                min(routes.values(), key=len).append(spec.id)
        return Solution(instance_id=instance.id, routes={key: tuple(orders) for key, orders in routes.items()})


def cost(view, nodes):
    yield from (DropPrice(order_id, "coverage", 1000) for order_id in nodes.order_node)
    yield DistancePrice("km", 1)


OWN_TOYS = (
    module("toy-cost", lambda api: api.add("objective", cost), uses=("drop-price", "distance-price")),
    module(
        "toy-seeded",
        lambda api: api.add("engine", Seeded()),
        provides=("engine",),
        requires=("instance",),
        supports=Supports(features=FEATURES),
    ),
    module(
        "toy-nobody",
        lambda api: api.add("constraints", lambda view, nodes: [Allowed(SOS.id, frozenset())]),
        uses=("allowed",),
    ),
)


def make_runtime(tmp_path, monkeypatch, engine):
    """Runtime с emergency-dispatch в слое деплойера из deployer.json; день, инженеры и заявки уже в хранилище."""
    for plugin in (*TOYS, *OWN_TOYS):
        monkeypatch.setitem(sys.modules, plugin.__name__, plugin)
    plugins = (*BASE, engine, "emergency-dispatch")
    deployer = loader.deployer_layer().model_copy(update={"plugins": plugins})
    registry = cache(lambda chosen: loader.load(chosen, deployer, tmp_path / "data", tmp_path / "cache"))
    store = open_store(tmp_path / "store", registry(plugins).record_types())
    store.apply(DAY.id, DISPATCHER, "kernel.import", [Put(DAY), *map(Put, ENGINEERS), *map(Put, ORDERS)], CLOCK)
    return Runtime(store=store, registry=registry, deployer=deployer, clock=lambda: CLOCK)


def select_first_plan(runtime):
    """Утренний план дня, выбранный к исполнению: e1 o1 o3 o5 o7, e2 o2 o4 o6 o8, выезд в 9:00."""
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=day.params_for(runtime, ()))
    plan = day.commit(runtime, request, day.compute(runtime, request))
    day.select(runtime, DISPATCHER, plan.id)
    return plan


def emergency_at(runtime, selected, at, plugins=()):
    """Заявка SOS у базы приходит событием в минуту at; запрос пересчёта от выбранного плана."""
    runtime.store.apply(DAY.id, DISPATCHER, "toy.order", [Put(SOS)], CLOCK)
    event = Event(id="sos", at=at, kind=ORDER_ADDED, data={"order_id": SOS.id})
    layers = (Layer(name="plan", plugins=(*selected.params.plugins, *plugins)),) if plugins else ()
    params = day.params_for(runtime, layers) if plugins else selected.params
    return day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params, events=(event,), base_id=selected.id)


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    return make_runtime(tmp_path, monkeypatch, "toy-seeded")


@pytest.fixture
def selected(runtime):
    return select_first_plan(runtime)


@pytest.fixture
def replanned(runtime, selected):
    request = emergency_at(runtime, selected, 560)
    since = len(runtime.store.journal(DAY.id))
    outcome = day.compute(runtime, request)
    return request, outcome, runtime.store.journal(DAY.id)[since:]


def first_open_visit(evaluation, engineer_id):
    return next(visit for visit in evaluation.routes[engineer_id].visits if not visit.frozen)


def test_the_emergency_goes_first_to_the_engineer_who_can_start_earliest(replanned):
    _, outcome, _ = replanned

    visit = first_open_visit(outcome.evaluation, "e1")

    assert (visit.order_id, visit.start) == ("SOS", 576)
    assert outcome.evaluation.violations == ()


def test_the_engine_gets_the_pinned_first_visit_and_a_seed_that_starts_with_it(replanned):
    _, outcome, _ = replanned

    routes = {spec.id: spec for spec in outcome.instance.routes}

    assert (routes["e1"].first_visit, routes["e2"].first_visit) == ("SOS", None)
    assert outcome.instance.initial["e1"] == ("SOS", "o3", "o5", "o7")


def test_an_emergency_taken_by_a_command_is_pinned_in_the_next_calculation(runtime, selected):
    event = Event(id="sos", at=560, kind=ORDER_ADDED, data={"order_id": SOS.id})
    taken = [Put(SOS), Put(event), Put(Dispatch(SOS.id, "e1", 560))]
    runtime.store.apply(DAY.id, DISPATCHER, "toy.command", taken, CLOCK)
    request = day.PlanRequest(
        day_id=DAY.id, actor=DISPATCHER, params=selected.params, base_id=selected.id, at_s=560 * 60
    )

    outcome = day.compute(runtime, request)

    assert {spec.id: spec.first_visit for spec in outcome.instance.routes} == {"e1": "SOS", "e2": None}


def test_a_later_recalculation_does_not_pin_an_earlier_emergency_again(runtime, replanned):
    request, outcome, _ = replanned
    plan = day.commit(runtime, request, outcome)
    day.select(runtime, DISPATCHER, plan.id)
    delayed = Event(id="late", at=562, kind=ENGINEER_DELAYED, data={"engineer_id": "e1", "minutes": 600})

    later = day.compute(runtime, replace(request, events=(delayed,), base_id=plan.id, params=plan.params))

    assert {spec.id: spec.first_visit for spec in later.instance.routes} == {"e1": None, "e2": None}


def test_only_the_event_is_journaled_and_the_dispatch_reaches_the_day_at_select(runtime, replanned):
    request, outcome, written = replanned

    plan = day.commit(runtime, request, outcome)
    before_select = runtime.store.records(DAY.id).get(Dispatch, SOS.id)
    day.select(runtime, DISPATCHER, plan.id)
    records = runtime.store.records(DAY.id)

    assert [(entry.action, [type(change.record) for change in entry.changes]) for entry in written] == [
        ("kernel.event", [Event])
    ]
    assert before_select is None
    assert records.get(Dispatch, SOS.id) == Dispatch(SOS.id, "e1", 560)
    assert records.get(Order, SOS.id).fields == {"priority": "urgent", "reported_live": True, "reported_at": 560}


def test_the_order_card_says_why_this_engineer(runtime, replanned):
    request, outcome, _ = replanned
    plan = day.commit(runtime, request, outcome)
    view = open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, 560 * 60, plan_id=plan.id), plan.params, plan)

    lines = [view.text(line.message) for line in view.explain(outcome.evaluation) if line.order_id == SOS.id]

    assert lines == [
        (
            "Авария стоит первым свободным визитом назначенного инженера; "
            "он выбран по самому раннему допустимому началу работ с учётом текущей работы и правил плана"
        )
    ]


def test_the_card_of_a_turned_around_engineer_names_only_the_interrupted_trip(runtime, selected):
    view = open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, 560 * 60), selected.params, selected)

    line = view.text(message("emergency-dispatch", "from-current-point", order="o1"))

    assert line == "Выезд из текущей точки; поездка к заявке o1 прервана"


def test_two_emergencies_of_one_request_on_one_engineer_are_a_conflict_and_only_the_first_is_carded(
    runtime, selected
):
    second = Order(id="SOS2", point=Point(55.751, 37.60), fields={"priority": "urgent"})
    runtime.store.apply(DAY.id, DISPATCHER, "toy.order", [Put(second)], CLOCK)
    events = tuple(Event(id=item.id, at=560, kind=ORDER_ADDED, data={"order_id": item.id}) for item in (SOS, second))
    request = replace(emergency_at(runtime, selected, 560), events=events)

    outcome = day.compute(runtime, request)
    plan = day.commit(runtime, request, outcome)
    view = open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, 560 * 60, plan_id=plan.id), plan.params, plan)
    lines = view.explain(outcome.evaluation)
    carded = [line.order_id for line in lines if line.message.key == "emergency-dispatch.chosen"]

    assert "kernel.first-visit.conflict" in [note.key for note in plan.notes]
    assert carded == [first_open_visit(outcome.evaluation, "e1").order_id]


def test_an_emergency_nobody_can_take_goes_to_the_common_calculation(runtime, selected):
    request = emergency_at(runtime, selected, 560, plugins=("toy-nobody",))

    outcome = day.compute(runtime, request)

    assert [change.record for change in outcome.changes if isinstance(change.record, Dispatch)] == []
    assert SOS.id in outcome.evaluation.unassigned


def test_an_engineer_on_the_way_is_turned_around_from_his_current_point(runtime, selected):
    request = emergency_at(runtime, selected, 541)

    outcome = day.compute(runtime, request)
    drafted = [change.record for change in outcome.changes]

    assert Dispatch(SOS.id, "e1", 541, released="o1") in drafted
    assert StatusFact("e1", "o1", "interrupted", 541 * 60, "emergency-dispatch") in drafted
    assert (first_open_visit(outcome.evaluation, "e1").order_id, first_open_visit(outcome.evaluation, "e1").start) == (
        "SOS",
        542,
    )
    assert any(isinstance(record, PositionFact) and record.engineer_id == "e1" for record in drafted)


@pytest.mark.parametrize(
    ("statuses", "turned"), [(("departed",), True), (("departed", "arrived"), False)], ids=["on-the-way", "on-site"]
)
def test_an_engineer_on_the_way_by_field_facts_is_stopped_where_he_has_got_to(runtime, selected, statuses, turned):
    facts = [Put(StatusFact("e1", "o1", status, (540 + index) * 60)) for index, status in enumerate(statuses)]
    runtime.store.apply(DAY.id, DISPATCHER, "toy.fact", facts, CLOCK)
    state = day.state_at(runtime, DAY.id, 542 * 60, plan_id=selected.id)
    view = open_view(runtime, DISPATCHER, state, selected.params, selected)

    found = detour(view, state.engineers["e1"], 542)
    marks = [change.record for change in found.changes if isinstance(change.record, PositionFact)]

    assert (found.released, len(marks)) == (("o1", 1) if turned else (None, 0))
    if turned:
        stop = StatusFact("e1", "o1", "interrupted", 542 * 60, "emergency-dispatch")
        assert stop in [change.record for change in found.changes]
        assert marks[0].point.lat == pytest.approx(55.75 + 0.01 * 2 / 3)


def reported_at(selected, at):
    """Авария без заявки в дне приходит событием плагина в минуту at; запрос пересчёта от выбранного плана."""
    event = Event(id="call", at=at, kind=URGENT_ORDER, data=CALL)
    return day.PlanRequest(
        day_id=DAY.id, actor=DISPATCHER, params=selected.params, events=(event,), base_id=selected.id
    )


def test_an_emergency_without_an_order_brings_its_order_to_the_day_only_at_select(runtime, selected):
    request = reported_at(selected, 560)
    since = len(runtime.store.journal(DAY.id))
    outcome = day.compute(runtime, request)
    written = runtime.store.journal(DAY.id)[since:]

    plan = day.commit(runtime, request, outcome)
    before_select = runtime.store.records(DAY.id).get(Order, "SOS-009")
    day.select(runtime, DISPATCHER, plan.id)
    created = runtime.store.records(DAY.id).get(Order, "SOS-009")

    assert [(entry.action, [type(change.record) for change in entry.changes]) for entry in written] == [
        ("kernel.event", [Event])
    ]
    assert before_select is None
    assert (created.point, created.fields["priority"], created.fields["reported_at"]) == (Point(55.75, 37.60, "У базы"), "urgent", 560)
    assert any("SOS-009" in orders for orders in outcome.plan.routes.values())


def calls_at(selected, *calls):
    """События urgent-order одним запросом пересчёта от выбранного плана: (id события, данные сверх CALL)."""
    events = tuple(Event(id=event_id, at=560, kind=URGENT_ORDER, data={**CALL, **data}) for event_id, data in calls)
    return day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=selected.params, events=events, base_id=selected.id)


def urgent_addresses(runtime):
    orders = runtime.store.records(DAY.id).all(Order)
    return {order.id: order.fields["address"] for order in orders if order.fields.get("priority") == "urgent"}


def test_emergency_calls_of_one_request_keep_an_order_each(runtime, selected):
    request = calls_at(
        selected,
        ("call-1", {}),
        ("call-2", {"lat": 55.80, "address": "Второй адрес"}),
        ("call-3", {"order_id": "SOS-X", "address": "Третий адрес"}),
        ("call-4", {"order_id": "SOS-X", "address": "Четвёртый адрес"}),
    )

    day.select(runtime, DISPATCHER, day.commit(runtime, request, day.compute(runtime, request)).id)

    assert urgent_addresses(runtime) == {
        "SOS-009": "У базы",
        "SOS-010": "Второй адрес",
        "SOS-X": "Третий адрес",
        "SOS-011": "Четвёртый адрес",
    }


def test_a_repeated_emergency_call_keeps_its_order(runtime, selected):
    first = calls_at(selected, ("call", {}))
    plan = day.commit(runtime, first, day.compute(runtime, first))
    day.select(runtime, DISPATCHER, plan.id)
    again = replace(calls_at(selected, ("call", {})), params=plan.params, base_id=plan.id)

    day.select(runtime, DISPATCHER, day.commit(runtime, again, day.compute(runtime, again)).id)

    assert urgent_addresses(runtime) == {"SOS-009": "У базы"}


def test_a_restarted_day_gets_no_pin_and_no_card_from_a_dispatch_of_the_old_run(runtime, selected):
    request = reported_at(selected, 560)
    day.select(runtime, DISPATCHER, day.commit(runtime, request, day.compute(runtime, request)).id)
    old = Dispatch("SOS-009", "e1", 560, released="o1")
    runtime.store.apply(DAY.id, DISPATCHER, "toy.dispatch", [Put(old)], CLOCK)
    run = day.restart(runtime, DISPATCHER, DAY.id)
    fresh = day.PlanRequest(day_id=run.id, actor=DISPATCHER, params=selected.params)

    outcome = day.compute(runtime, fresh)
    plan = day.commit(runtime, fresh, outcome)
    view = open_view(runtime, DISPATCHER, day.state_at(runtime, run.id, 0, plan_id=plan.id), plan.params, plan)

    assert {spec.first_visit for spec in outcome.instance.routes} == {None}
    assert [line for line in view.explain(outcome.evaluation) if line.order_id == old.id] == []


def test_an_emergency_without_an_order_goes_first_to_the_engineer_who_can_start_earliest(runtime, selected):
    outcome = day.compute(runtime, reported_at(selected, 560))

    visit = first_open_visit(outcome.evaluation, "e1")

    assert (visit.order_id, visit.start) == ("SOS-009", 576)


@pytest.mark.slow
def test_the_ortools_engine_puts_the_emergency_first_for_the_chosen_engineer(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, "engine-ortools")
    selected = select_first_plan(runtime)
    request = emergency_at(runtime, selected, 560)

    outcome = day.compute(runtime, request)
    chosen = next(change.record for change in outcome.changes if isinstance(change.record, Dispatch))

    assert first_open_visit(outcome.evaluation, chosen.engineer_id).order_id == SOS.id
    assert outcome.evaluation.violations == () and outcome.evaluation.unassigned == ()
