"""Аварийный выезд через настоящее ядро: загрузчик с конфигом деплойера, хранилище, расчёт, принятие и выбор."""

import sys
from dataclasses import dataclass, replace
from functools import cache

import pytest
from planner.kernel.changes import Actor, Put
from planner.kernel.messages import message
from planner.kernel.records import (
    ENGINEER_DELAYED,
    ENGINEER_UNAVAILABLE,
    ORDER_ADDED,
    ORDER_CANCELLED,
    ORDER_POSTPONED,
    Day,
    Engineer,
    Event,
    Order,
    Plan,
    Point,
    PositionFact,
    StatusFact,
)
from planner.kernel.runtime import day, loader
from planner.kernel.runtime.read.card import read as read_card
from planner.kernel.runtime.read.day import read as read_day
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime, open_view
from planner.kernel.settings import Layer
from planner.kernel.terms import Allowed, DistancePrice, DropPrice
from planner.kernel.views import CardArgs, DayArgs
from planner.kernel.vocabulary import FEATURES as ALL_FEATURES
from planner.kernel.vocabulary import Solution, Supports
from planner.paths import DATA_DIR
from planner.plugins.data_beeline.records import DayPresets
from planner.plugins.data_beeline.systems import import_scenario_json
from planner.plugins.emergency_dispatch import Dispatch, Unserved
from planner.plugins.emergency_dispatch.dispatch import detour
from planner.plugins.emergency_dispatch.order import URGENT_ORDER

from tests.acceptance.toy import DAYS
from tests.kernel.fakes import FakeView, empty_day
from tests.kernel.runtime.test_end_to_end import DEPOT, TOYS, module

DAY = Day(id="d1", date="2026-10-19")
CLOCK = "2026-10-19T08:00:00+03:00"
DISPATCHER = Actor(kind="session", id="s1")
ORDERS = tuple(Order(id=f"o{index}", point=Point(55.75 + index / 100, 37.60)) for index in range(1, 9))
ENGINEERS = (Engineer(id="e1", name="Иванов", mode="car"), Engineer(id="e2", name="Петров", mode="car"))
SOS = Order(id="SOS", point=DEPOT, fields={"priority": "urgent"})
BASE = ("toy-start", "toy-travel", "toy-duration", "toy-cost")
CALL = {"lat": 55.75, "lon": 37.60, "address": "У базы", "window_start": 540, "window_end": 1200, "duration_min": 30}


@dataclass(frozen=True)
class Seeded:
    """Движок для теста: стартовое решение и допустимые вставки в конец самого короткого разрешённого маршрута."""

    def solve(self, instance, progress, view):
        routes = {spec.id: [] for spec in instance.routes}
        done = {key: tuple(visit.order_id for visit in state.done) for key, state in view.day.engineers.items()}
        seeded = {order_id: key for key, orders in instance.initial.items() for order_id in orders}
        specs = {spec.id: spec for spec in instance.orders}
        pending = [specs[order_id] for order_id in seeded if order_id in specs]
        pending.extend(spec for spec in instance.orders if spec.id not in seeded)
        for spec in pending:
            allowed = [key for key in routes if spec.allowed is None or key in spec.allowed]
            for key in sorted(allowed, key=lambda key: (key != seeded.get(spec.id), len(routes[key]))):
                trial = {**done, **{route: (*done.get(route, ()), *orders) for route, orders in routes.items()}}
                trial[key] += (spec.id,)
                if not view.evaluate(trial).violations:
                    routes[key].append(spec.id)
                    break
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
        supports=Supports(features=ALL_FEATURES),
    ),
    module(
        "toy-minutes",
        lambda api: api.add("duration", lambda order, view: order.fields.get("duration_min", 30)),
        provides=("duration",),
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
    assert next(order for order in outcome.instance.orders if order.id == SOS.id).allowed == ("e1",)
    assert outcome.instance.initial["e1"] == ("SOS", "o3", "o5", "o7")


@pytest.mark.parametrize("priority_tier", [1, "1"])
def test_a_first_tier_order_with_normal_priority_is_dispatched_first(runtime, selected, priority_tier):
    request = emergency_at(runtime, selected, 560)
    emergency = replace(SOS, fields={"priority": "normal", "priority_tier": priority_tier})
    runtime.store.apply(DAY.id, DISPATCHER, "toy.order", [Put(emergency)], CLOCK)

    outcome = day.compute(runtime, request)

    assert {spec.id: spec.first_visit for spec in outcome.instance.routes} == {"e1": "SOS", "e2": None}
    assert first_open_visit(outcome.evaluation, "e1").order_id == "SOS"
    assert next(order for order in outcome.instance.orders if order.id == SOS.id).allowed == ("e1",)
    assert outcome.evaluation.violations == ()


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


def test_event_and_plan_are_committed_together_and_dispatch_reaches_the_day_at_select(runtime, replanned):
    request, outcome, written = replanned
    assert written == ()
    assert runtime.store.records(DAY.id).get(Event, request.events[0].id) is None
    since = runtime.store.last_seq(DAY.id)

    plan = day.commit(runtime, request, outcome)
    committed = runtime.store.journal(DAY.id, since)
    before_select = runtime.store.records(DAY.id).get(Dispatch, SOS.id)
    day.select(runtime, DISPATCHER, plan.id)
    records = runtime.store.records(DAY.id)

    assert [(entry.action, [type(change.record) for change in entry.changes]) for entry in committed] == [
        ("kernel.event", [Event]), ("kernel.commit", [Plan]),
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
        "Исполнитель Иванов: в 09:20 на работе по заявке o1; ожидаемое прибытие 09:36, начало работ 09:36",
        (
            "Авария стоит первым свободным визитом назначенного инженера; "
            "он выбран по самому раннему допустимому началу работ с учётом текущей работы и правил плана"
        )
    ]


def test_the_card_of_a_turned_around_engineer_names_only_the_interrupted_trip(runtime, selected):
    view = open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, 560 * 60), selected.params, selected)

    line = view.text(message("emergency-dispatch", "from-current-point", order="o1"))

    assert line == "Выезд из текущей точки; поездка к заявке o1 прервана"


def test_two_emergencies_of_one_request_on_one_engineer_queue_without_a_conflict(runtime, selected):
    second = Order(id="SOS2", point=Point(55.751, 37.60), fields={"priority": "urgent"})
    away = Event(id="away", at=550, kind=ENGINEER_UNAVAILABLE, data={"engineer_id": "e2"})
    runtime.store.apply(DAY.id, DISPATCHER, "toy.order", [Put(second), Put(away)], CLOCK)
    events = tuple(Event(id=item.id, at=560, kind=ORDER_ADDED, data={"order_id": item.id}) for item in (SOS, second))
    request = replace(emergency_at(runtime, selected, 560), events=events)

    outcome = day.compute(runtime, request)
    plan = day.commit(runtime, request, outcome)
    view = open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, 560 * 60, plan_id=plan.id), plan.params, plan)
    lines = [(line.order_id, line.message.key) for line in view.explain(outcome.evaluation)]

    assert "kernel.first-visit.conflict" not in [note.key for note in plan.notes]
    assert first_open_visit(outcome.evaluation, "e1").order_id == SOS.id
    assert (SOS.id, "emergency-dispatch.chosen") in lines
    assert (second.id, "emergency-dispatch.queued") in lines


def test_the_second_emergency_of_one_request_is_tried_behind_the_first(runtime, selected):
    second = Order(id="SOS2", point=Point(55.751, 37.60), fields={"priority": "urgent"})
    runtime.store.apply(DAY.id, DISPATCHER, "toy.order", [Put(second)], CLOCK)
    events = tuple(Event(id=item.id, at=560, kind=ORDER_ADDED, data={"order_id": item.id}) for item in (SOS, second))

    outcome = day.compute(runtime, replace(emergency_at(runtime, selected, 560), events=events))
    records = [change.record for change in outcome.changes]
    dispatched = {record.id: record.engineer_id for record in records if isinstance(record, Dispatch)}

    assert dispatched == {SOS.id: "e1", second.id: "e2"}
    assert (first_open_visit(outcome.evaluation, "e2").order_id, first_open_visit(outcome.evaluation, "e2").start) == (
        second.id,
        580,
    )


def sent(runtime, base, *events):
    """События одним запросом от плана base: план записан и выбран."""
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=base.params, events=events, base_id=base.id)
    outcome = day.compute(runtime, request)
    plan = day.commit(runtime, request, outcome)
    day.select(runtime, DISPATCHER, plan.id)
    return outcome, plan


@pytest.mark.parametrize(
    ("kind", "data"),
    [(ORDER_CANCELLED, {"order_id": SOS.id}), (ORDER_POSTPONED, {"order_id": SOS.id, "until": 1300})],
    ids=["cancelled", "postponed"],
)
def test_an_emergency_that_left_the_day_does_not_hold_its_engineer(runtime, selected, kind, data):
    _, plan = sent(runtime, selected, *emergency_at(runtime, selected, 560).events)
    away = Event(id="away", at=561, kind=ENGINEER_UNAVAILABLE, data={"engineer_id": "e2"})
    _, plan = sent(runtime, plan, Event(id="gone", at=561, kind=kind, data=data), away)
    second = Order(id="SOS2", point=DEPOT, fields={"priority": "urgent"})
    runtime.store.apply(DAY.id, DISPATCHER, "toy.order", [Put(second)], CLOCK)

    outcome, _ = sent(runtime, plan, Event(id="sos2", at=562, kind=ORDER_ADDED, data={"order_id": second.id}))
    visit = first_open_visit(outcome.evaluation, "e1")

    assert Dispatch(second.id, "e1", 562) in [change.record for change in outcome.changes]
    assert (visit.order_id, visit.start) == (second.id, 576)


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

    assert (found.released, [mark.at_s for mark in marks]) == (("o1", [540 * 60, 542 * 60]) if turned else (None, []))
    if turned:
        stop = StatusFact("e1", "o1", "interrupted", 542 * 60, "emergency-dispatch")
        assert stop in [change.record for change in found.changes]
        assert [change.record.status for change in found.changes if isinstance(change.record, StatusFact)] == [
            "interrupted"
        ]
        assert marks[-1].point.lat == pytest.approx(55.75 + 0.01 * 2 / 3)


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
    assert written == ()
    assert runtime.store.records(DAY.id).get(Event, request.events[0].id) is None

    plan = day.commit(runtime, request, outcome)
    committed = runtime.store.journal(DAY.id)[since:]
    before_select = runtime.store.records(DAY.id).get(Order, "SOS-009")
    day.select(runtime, DISPATCHER, plan.id)
    created = runtime.store.records(DAY.id).get(Order, "SOS-009")

    assert [(entry.action, [type(change.record) for change in entry.changes]) for entry in committed] == [
        ("kernel.event", [Event]), ("kernel.commit", [Plan]),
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


def test_interrupted_trip_without_field_facts_keeps_spent_minutes_and_metres(runtime, selected):
    request = emergency_at(runtime, selected, 542)
    day.select(runtime, DISPATCHER, day.commit(runtime, request, day.compute(runtime, request)).id)

    seen = read_day(runtime, DISPATCHER, DayArgs(day_id=DAY.id, at_s=542 * 60))
    [trip] = [visit for visit in seen.actual["e1"].visits if visit.order_id == "o1"]

    assert (trip.frozen, trip.travel_min) == (False, 542 - 540)
    assert trip.travel_m > 0


RULES = ("data-beeline", "start-office", "travel-basic", "travel-roads", "toy-minutes", "skills-equipment", "time-windows")
TIERS = {"kernel": {"tiers": ["emergency", "coverage", "engineers", "km"]}}


def toy_day(tmp_path, monkeypatch, name):
    """Runtime с настоящими правилами и днём name из data-beeline (toy-* или встроенный); заготовки событий дня."""
    for plugin in OWN_TOYS:
        monkeypatch.setitem(sys.modules, plugin.__name__, plugin)
    plugins = (*RULES, "coverage-tiers", "toy-seeded", "emergency-dispatch")
    deployer = Layer(name="deployer", plugins=plugins, settings=TIERS)
    registry = cache(lambda chosen: loader.load(chosen, deployer, DATA_DIR, tmp_path / "cache"))
    store = open_store(tmp_path / "store", registry(plugins).record_types())
    files = {name: DAYS.get(name, b"")}
    changes = import_scenario_json(DATA_DIR, files, FakeView(records=(DAY,), day=empty_day(DAY.id)))
    store.apply(DAY.id, DISPATCHER, "kernel.import", changes, CLOCK)
    [presets] = [change.record for change in changes if isinstance(change.record, DayPresets)]
    return Runtime(store=store, registry=registry, deployer=deployer, clock=lambda: CLOCK), presets.presets


def fire(runtime, base, presets, index):
    """Заготовка index приходит событием: расчёт от плана base, план записан и выбран."""
    preset = presets[index]
    runtime.store.apply(DAY.id, DISPATCHER, "toy.order", [Put(preset.order)], CLOCK)
    return sent(runtime, base, Event(id=f"preset-{index}", at=preset.at, kind=preset.kind, data=dict(preset.data)))


def card(runtime, plan, outcome, order_id, at):
    view = open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, at * 60, plan_id=plan.id), plan.params, plan)
    return [line.message for line in view.explain(outcome.evaluation) if line.order_id == order_id]


def visits_after(outcome, engineer_id, at):
    return [visit for visit in outcome.evaluation.routes[engineer_id].visits if visit.finish > at]


@pytest.mark.parametrize("fired", [(0, 1), (1, 0)], ids=["by-id", "against-id"])
def test_second_emergency_waits_for_the_first(tmp_path, monkeypatch, fired):
    runtime, presets = toy_day(tmp_path, monkeypatch, "toy-two-emergencies")
    _, plan = fire(runtime, select_first_plan(runtime), presets, fired[0])

    outcome, plan = fire(runtime, plan, presets, fired[1])
    visits = [visit for visit in outcome.evaluation.routes["TE-E"].visits if not visit.frozen]
    names = tuple(presets[index].order.id for index in fired)
    first, second = (next(visit for visit in visits if visit.order_id == name) for name in names)

    assert visits[0].order_id == names[0]
    assert second.start >= first.finish
    assert message("emergency-dispatch", "queued", order=names[0]) in card(runtime, plan, outcome, names[1], 600)


def test_nobody_can_take_the_emergency(tmp_path, monkeypatch):
    runtime, presets = toy_day(tmp_path, monkeypatch, "toy-two-emergencies")
    selected = select_first_plan(runtime)
    away = Event(id="away", at=570, kind=ENGINEER_UNAVAILABLE, data={"engineer_id": "TE-E"})
    runtime.store.apply(DAY.id, DISPATCHER, "toy.event", [Put(away)], CLOCK)

    outcome, plan = fire(runtime, selected, presets, 0)
    lines = card(runtime, plan, outcome, "TE-U1", 600)
    nobody = lines.index(message("emergency-dispatch", "nobody"))

    assert [change.record for change in outcome.changes if isinstance(change.record, Dispatch)] == []
    assert "TE-U1" in outcome.evaluation.unassigned
    assert [visit.order_id for visit in visits_after(outcome, "TE-E", 570) if not visit.frozen] == []
    assert lines[nobody + 1] == message("emergency-dispatch", "no-engineer")
    runtime.store.close()
    reopened = open_store(tmp_path / "store", runtime.registry(plan.params.plugins).record_types())
    assert reopened.records(DAY.id).all(Unserved) == runtime.store.records(DAY.id).all(Unserved) != ()


def test_the_first_emergency_of_stage2_demo_stays_first_after_the_second(tmp_path, monkeypatch):
    runtime, presets = toy_day(tmp_path, monkeypatch, "stage2-demo")
    _, plan = fire(runtime, select_first_plan(runtime), presets, 0)

    outcome, _ = fire(runtime, plan, presets, 1)
    visits = visits_after(outcome, "S-LEAD", presets[1].at)

    assert [visit.order_id for visit in visits[:2]] == ["S-U1", "S-U2"]
    assert visits[1].start >= visits[0].finish


@pytest.mark.parametrize(
    ("at", "facts", "state"),
    [(545, (), "on-the-way"), (545, (("departed", 540), ("arrived", 544)), "at-work"), (560, (), "at-work")],
    ids=["on-the-way", "on-site-by-facts", "on-site-by-plan"],
)
def test_the_card_names_the_executor_state_start_and_arrival(tmp_path, monkeypatch, at, facts, state):
    runtime, presets = toy_day(tmp_path, monkeypatch, "stage2-demo")
    selected = select_first_plan(runtime)
    marks = [Put(StatusFact("S-LEAD", "S-A", status, minute * 60)) for status, minute in facts]
    runtime.store.apply(DAY.id, DISPATCHER, "toy.fact", marks, CLOCK)

    outcome, plan = fire(runtime, selected, (replace(presets[0], at=at),), 0)
    card = read_card(runtime, DISPATCHER, CardArgs(day_id=DAY.id, plan_id=plan.id, order_id="S-U1"))
    [line] = [item.message for item in card.explanations if item.message.key == "emergency-dispatch.executor"]
    route = outcome.evaluation.routes["S-LEAD"].visits
    emergency = next(visit for visit in route if visit.order_id == "S-U1")
    current = next((visit for visit in route if visit.order_id == "S-A"), None)
    view = open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, at * 60, plan_id=plan.id), plan.params, plan)
    texts = [view.text(item.message) for item in card.explanations]

    assert line.params == {
        "engineer": "Старший инженер · автомобиль",
        "at": at,
        "state": state,
        "order": "S-A",
        "start": emergency.start,
        "arrive": emergency.arrive,
    }
    assert state == "on-the-way" or (current is not None and emergency.start >= current.finish)
    assert not [text for text in texts if "гарантир" in text.lower() or "sla" in text.lower()]


@pytest.mark.slow
def test_the_ortools_engine_puts_the_emergency_first_for_the_chosen_engineer(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, "engine-ortools")
    selected = select_first_plan(runtime)
    request = emergency_at(runtime, selected, 560)

    outcome = day.compute(runtime, request)
    chosen = next(change.record for change in outcome.changes if isinstance(change.record, Dispatch))

    assert first_open_visit(outcome.evaluation, chosen.engineer_id).order_id == SOS.id
    assert outcome.evaluation.violations == () and outcome.evaluation.unassigned == ()
