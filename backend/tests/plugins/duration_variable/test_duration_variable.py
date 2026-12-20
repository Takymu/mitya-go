import math
import time
from dataclasses import replace
from functools import cache

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from planner.ingest import store
from planner.kernel.changes import Block, CommandCall, Put
from planner.kernel.records import StatusFact
from planner.kernel.runtime import commands, day, http, loader
from planner.plugins.duration_variable import MANIFEST
from planner.plugins.duration_variable.model import imported

from tests.plugins.duration_normative.kernel import (
    CLOCK,
    DATA,
    DAY,
    DISPATCHER,
    NORMATIVE,
    SOLVING,
    VARIABLE,
    compute,
    from_scenario,
    make_runtime,
    order,
    params,
    view_of,
)

PLAIN = {"duration-variable": {"synthesize": False}}
ORDERS = (
    order("connection", work_type="Подключение", hd_type="Конвергенция абонента", skill="connection"),
    order("gigabit", work_type="Подключение", hd_type="Конвергенция абонента", skill="connection", gigabit=True),
    order("accident", work_type="Глобальная проблема", hd_type="Авария", skill="emergency"),
    order("repair", work_type="Локальная заявка", hd_type="Разрывы", skill="local"),
    order("given", work_type="Подключение", hd_type="Конвергенция абонента", skill="connection", duration_min=95),
)
HOUSE_EDIT = {"floor": 12, "elevator": False, "wiring": "complex"}
HOUSE = {"floor": 12, "elevator": False, "entrances": 2, "apartments": 80, "wiring": "complex"}


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    return make_runtime(tmp_path, monkeypatch, ORDERS)


def by_id(order_id):
    return next(item for item in ORDERS if item.id == order_id)


def set_factors(runtime, order_id, request_id="r1", **factors):
    call = CommandCall(
        name="duration-variable.set-factors",
        args={"order_id": order_id, "factors": factors},
        day_id="d1",
        request_id=request_id,
    )
    return commands.execute(runtime, call, DISPATCHER)


def card(runtime, plugins=(*VARIABLE, *SOLVING), settings=PLAIN):
    outcome = compute(runtime, plugins, settings)
    view = view_of(runtime, plugins, settings)
    lines = [line for line in view.explain(outcome.evaluation) if line.topic == "duration"]
    return {item.id: [view.text(line.message) for line in lines if line.order_id == item.id] for item in ORDERS}


def test_without_house_factors_the_normative_stays_as_is(runtime):
    view = view_of(runtime, VARIABLE, PLAIN)

    assert [view.duration(item) for item in ORDERS] == [70, 70, 80, 30, 95]


def test_an_address_of_another_type_counts_as_missing(tmp_path, monkeypatch):
    odd = order("odd", work_type="Глобальная проблема", hd_type="Авария", skill="emergency", address=5)
    view = view_of(make_runtime(tmp_path, monkeypatch, (odd,)), VARIABLE)

    assert view.duration(odd) == view.duration(replace(odd, fields={**odd.fields, "address": None}))


@pytest.mark.parametrize("key", ["no_lift_medium", "no_lift_high", "wiring_ready", "wiring_complex", "gigabit"])
@pytest.mark.parametrize("value", [math.inf, math.nan, 1e307], ids=["inf", "nan", "huge"])
def test_a_coefficient_setting_out_of_range_is_refused(runtime, key, value):
    assert isinstance(params(runtime, VARIABLE, {"duration-variable": {key: value}}), Block)


def test_synthetic_houses_follow_the_variant_seed(runtime):
    views = [view_of(runtime, VARIABLE, settings) for settings in ({}, {"kernel": {"seed": 7}})]

    default, other = ([view.duration(item) for item in ORDERS] for view in views)

    assert default != other


@pytest.mark.parametrize(
    ("order_id", "factors", "minutes"),
    [
        ("connection", {"floor": 12, "elevator": False, "wiring": "complex"}, 103),
        ("gigabit", {"floor": 12, "elevator": False, "wiring": "complex", "gigabit": True}, 109),
        ("connection", {"floor": 6, "elevator": False}, 82),
        ("connection", {"floor": 4, "elevator": False, "wiring": "ready"}, 58),
        ("accident", {"entrances": 4, "apartments": 140}, 96),
        ("repair", {"floor": 9, "elevator": False, "wiring": "complex"}, 36),
    ],
    ids=["no-lift-high-complex", "with-gigabit", "no-lift-medium", "ready-wiring", "network-scale", "wiring-only-connection"],
)
def test_house_factors_scale_the_work_and_keep_the_paperwork(runtime, order_id, factors, minutes):
    set_factors(runtime, order_id, **factors)

    assert view_of(runtime, VARIABLE, PLAIN).duration(by_id(order_id)) == minutes


@pytest.mark.parametrize(
    ("order_id", "factors", "reason"),
    [
        ("given", {"floor": 12}, "duration-variable.no-split"),
        ("missing", {"floor": 12}, "duration-variable.unknown-order"),
        ("connection", {"floor": 0}, "duration-variable.bad-factors"),
        ("connection", {"wiring": "golden"}, "duration-variable.bad-factors"),
        ("connection", {"flor": 12, "elevator": False}, "duration-variable.bad-factors"),
    ],
    ids=["duration-not-from-normative", "unknown-order", "floor-out-of-range", "unknown-wiring", "unknown-field"],
)
def test_factors_are_refused_with_a_reason(runtime, order_id, factors, reason):
    refused = set_factors(runtime, order_id, **factors)

    assert [item.key for item in refused.reasons] == [reason]


def test_factors_of_started_work_are_refused(runtime):
    started = StatusFact("e1", "connection", "started", 7 * 3600)
    runtime.store.apply(DAY.id, DISPATCHER, "test.fact", [Put(started)], CLOCK)

    refused = set_factors(runtime, "connection", floor=12, elevator=False)

    assert [item.key for item in refused.reasons] == ["duration-variable.started"]


def test_the_day_schedule_takes_the_scaled_duration_through_the_kernel(runtime):
    set_factors(runtime, "connection", floor=12, elevator=False, wiring="complex")

    outcome = compute(runtime, (*VARIABLE, *SOLVING), PLAIN)
    visits = {visit.order_id: visit for route in outcome.evaluation.routes.values() for visit in route.visits}

    assert {order_id: visit.finish - visit.start for order_id, visit in visits.items()} == {
        "connection": 103,
        "gigabit": 70,
        "accident": 80,
        "repair": 30,
        "given": 95,
    }


def test_the_order_card_shows_the_formula_and_each_house_factor(runtime):
    set_factors(runtime, "connection", floor=12, elevator=False, wiring="complex")

    lines = card(runtime)

    assert lines["connection"] == [
        "60 мин работ × 1.55 + 10 мин документов = 103 мин",
        "Этаж 12, без лифта: +35%",
        "Проводка требует сложной прокладки: +20%",
    ]
    assert lines["given"] == ["Длительность 95 мин из данных заявки"]


def test_a_whole_coefficient_reads_without_a_fraction(runtime):
    set_factors(runtime, "connection", floor=6, elevator=False, wiring="ready")

    assert card(runtime)["connection"][0] == "60 мин работ × 1 + 10 мин документов = 70 мин"


def test_an_unchanged_normative_is_explained_once_by_the_formula(runtime):
    set_factors(runtime, "connection", floor=6, elevator=False, wiring="ready")

    lines = card(runtime)

    assert lines["connection"] == [
        "60 мин работ × 1 + 10 мин документов = 70 мин",
        "Этаж 6, без лифта: +20%",
        "Проводка подготовлена: -20%",
    ]
    assert lines["repair"] == ["30 мин работ × 1 + 0 мин документов = 30 мин", "Данных о доме нет: коэффициент 1"]


def test_with_the_normative_answering_first_the_card_names_the_normative(runtime):
    set_factors(runtime, "connection", floor=12, elevator=False)

    lines = card(runtime, ("duration-normative", "duration-variable", *SOLVING))

    assert lines["connection"] == ["Норматив «Подключение клиентов Базовая»: 60 мин работ + 10 мин документов"]


def test_the_plan_counts_complex_and_simple_sites(runtime):
    set_factors(runtime, "connection", floor=12, elevator=False)
    set_factors(runtime, "gigabit", "r2", wiring="ready")

    metrics = {item.key: item.value for item in compute(runtime, (*VARIABLE, *SOLVING), PLAIN).evaluation.metrics}

    assert (metrics["duration-variable.complex"], metrics["duration-variable.simple"]) == (1, 1)


def test_sites_are_not_counted_when_the_schedule_kept_the_normative(runtime):
    set_factors(runtime, "connection", floor=12, elevator=False)
    plugins = ("duration-normative", "duration-variable", *SOLVING)

    metrics = {item.key: item.value for item in compute(runtime, plugins, PLAIN).evaluation.metrics}

    assert metrics["duration-variable.complex"] == 0


def test_without_the_normatives_provider_the_plugin_is_off(runtime):
    status = runtime.registry(("duration-variable",)).statuses["duration-variable"]

    assert (status.enabled, [reason.key for reason in status.reasons]) == (False, ["kernel.plugin.requires"])


def shipped(tmp_path, monkeypatch, orders):
    """Runtime с настройками плагинов из runtime/deployer.json и плагинами длительности с игрушками расчёта."""
    runtime = make_runtime(tmp_path, monkeypatch, orders)
    deployer = loader.deployer_layer().model_copy(update={"plugins": runtime.deployer.plugins, "required": ()})
    registry = cache(lambda plugins: loader.load(plugins, deployer, DATA, tmp_path / "shipped"))
    return replace(runtime, deployer=deployer, registry=registry)


def test_the_deployer_keeps_the_demo_normatives_and_a_plan_layer_brings_synthetic_houses(tmp_path, monkeypatch):
    orders = [from_scenario(item) for item in store.load("demo").orders]
    runtime = shipped(tmp_path, monkeypatch, orders)

    def service(plugins, settings=None):
        return {spec.id: spec.service_min for spec in view_of(runtime, plugins, settings).instance().orders}

    normative = service((*NORMATIVE, *SOLVING))

    assert service((*VARIABLE, *SOLVING)) == normative
    assert service((*VARIABLE, *SOLVING), {"duration-variable": {"synthesize": True}}) != normative


def committed(runtime, settings):
    """Записанный план варианта с плагинами длительности и игрушками расчёта."""
    request = day.PlanRequest(day_id="d1", actor=DISPATCHER, params=params(runtime, (*VARIABLE, *SOLVING), settings))
    return day.commit(runtime, request, day.compute(runtime, request))


def ask_factors(runtime, plan, order_id):
    app = FastAPI()
    app.include_router(http.router(runtime, commands.operations(runtime)))
    client = TestClient(app, headers={"X-Session": "s1"})
    body = {"day_id": "d1", "plan_id": plan.id, "order_id": order_id}
    return client.post("/api/queries/duration-variable.factors", json=body).json()


def test_factors_query_returns_source_and_model(runtime):
    set_factors(runtime, "connection", **HOUSE_EDIT)
    plain, synthetic = committed(runtime, PLAIN), committed(runtime, {})

    manual = ask_factors(runtime, plain, "connection")
    sources = [ask_factors(runtime, plan, "repair")["source"] for plan in (plain, synthetic)]

    assert manual["source"] == "manual" and manual["model"] == MANIFEST.version
    assert {name: manual["factors"][name] for name in ("floor", "elevator", "wiring")} == HOUSE_EDIT
    assert sources == ["none", "synthetic"]
    assert ask_factors(runtime, plain, "repair")["factors"] is None


def test_missing_factors_give_k_one_and_a_no_data_line(runtime):
    view = view_of(runtime, (*VARIABLE, *SOLVING), PLAIN)

    lines = card(runtime)

    assert {spec.id: spec.service_min for spec in view.instance().orders if spec.id != "given"} == {
        "connection": 70,
        "gigabit": 70,
        "accident": 80,
        "repair": 30,
    }
    assert lines["accident"][1:] == ["Данных о доме нет: коэффициент 1"]
    assert "Данных о доме нет: коэффициент 1" not in lines["given"]


def test_imported_fields_are_used_before_synthetic(tmp_path, monkeypatch):
    house = order("house", work_type="Подключение", hd_type="Конвергенция абонента", skill="connection", **HOUSE)
    runtime = make_runtime(tmp_path, monkeypatch, (house,))
    plan = committed(runtime, {})

    answer = ask_factors(runtime, plan, "house")

    assert answer["source"] == "import"
    assert {name: answer["factors"][name] for name in HOUSE} == HOUSE
    assert view_of(runtime, VARIABLE).duration(house) == 103


def test_an_imported_value_out_of_range_drops_only_itself(tmp_path, monkeypatch):
    fields = {**HOUSE, "apartments": 20000}
    house = order("house", work_type="Подключение", hd_type="Конвергенция абонента", skill="connection", **fields)
    runtime = make_runtime(tmp_path, monkeypatch, (house,))

    answer = ask_factors(runtime, committed(runtime, {}), "house")

    assert answer["source"] == "import"
    assert {name: answer["factors"][name] for name in HOUSE} == {**HOUSE, "apartments": None}
    assert view_of(runtime, VARIABLE).duration(house) == 103


def test_reading_imported_fields_stays_cheap_for_every_order_lookup():
    house = order("house", work_type="Подключение", hd_type="Конвергенция абонента", skill="connection", **HOUSE)
    started = time.perf_counter()

    for _ in range(200):
        imported(house)

    assert time.perf_counter() - started < 0.05


def test_a_manual_edit_replaces_only_the_imported_fields_it_names(tmp_path, monkeypatch):
    house = order("house", work_type="Подключение", hd_type="Конвергенция абонента", skill="connection", **HOUSE)
    runtime = make_runtime(tmp_path, monkeypatch, (house,))
    set_factors(runtime, "house", floor=3, elevator=True)

    answer = ask_factors(runtime, committed(runtime, {}), "house")

    assert answer["source"] == "manual"
    assert {name: answer["factors"][name] for name in HOUSE} == {**HOUSE, "floor": 3, "elevator": True}
    assert view_of(runtime, VARIABLE).duration(house) == 82


def test_clearing_the_manual_record_brings_back_the_imported_fields(tmp_path, monkeypatch):
    house = order("house", work_type="Подключение", hd_type="Конвергенция абонента", skill="connection", **HOUSE)
    runtime = make_runtime(tmp_path, monkeypatch, (house,))
    set_factors(runtime, "house", floor=3, elevator=True)
    clear = CommandCall(
        name="duration-variable.set-factors", args={"order_id": "house", "factors": None}, day_id="d1", request_id="r2"
    )

    cleared = commands.execute(runtime, clear, DISPATCHER)

    assert not isinstance(cleared, commands.Rejected), cleared
    assert ask_factors(runtime, committed(runtime, {}), "house")["source"] == "import"
    assert view_of(runtime, VARIABLE).duration(house) == 103


def test_a_second_manual_edit_keeps_the_fields_of_the_first(runtime):
    set_factors(runtime, "connection", floor=12, elevator=False)
    set_factors(runtime, "connection", "r2", wiring="complex")

    assert view_of(runtime, VARIABLE, PLAIN).duration(by_id("connection")) == 103


def test_metrics_base_and_adjusted_work_minutes(runtime):
    set_factors(runtime, "connection", floor=12, elevator=False, wiring="complex")

    metrics = {item.key: item for item in compute(runtime, (*VARIABLE, *SOLVING), PLAIN).evaluation.metrics}

    assert (metrics["duration-variable.base-min"].value, metrics["duration-variable.work-min"].value) == (250, 283)
    assert metrics["duration-variable.work-min"].unit == "min"


def test_adjusted_work_minutes_take_the_actual_time_of_finished_work(runtime):
    request = day.PlanRequest(day_id="d1", actor=DISPATCHER, params=params(runtime, (*VARIABLE, *SOLVING), PLAIN))
    outcome = day.compute(runtime, request)
    plan = day.commit(runtime, request, outcome)
    day.select(runtime, DISPATCHER, plan.id)
    visits = ((route.engineer_id, item) for route in outcome.evaluation.routes.values() for item in route.visits)
    engineer_id, visit = next((engineer_id, item) for engineer_id, item in visits if item.order_id == "connection")
    steps = {"departed": visit.depart, "arrived": visit.arrive, "started": visit.start, "finished": visit.start + 120}
    facts = [Put(StatusFact(engineer_id, "connection", status, minute * 60)) for status, minute in steps.items()]
    runtime.store.apply(DAY.id, DISPATCHER, "test.facts", facts, CLOCK)

    replanned = day.compute(runtime, replace(request, base_id=plan.id, at_s=(visit.start + 130) * 60))

    metrics = {item.key: item.value for item in replanned.evaluation.metrics}
    assert (metrics["duration-variable.base-min"], metrics["duration-variable.work-min"]) == (250, 300)


def test_minute_metrics_are_named_as_time_on_orders_with_the_paperwork(runtime):
    view = view_of(runtime, (*VARIABLE, *SOLVING), PLAIN)
    metrics = compute(runtime, (*VARIABLE, *SOLVING), PLAIN).evaluation.metrics

    labels = {item.key: view.text(item.label) for item in metrics}

    assert labels["duration-variable.base-min"] == "Время на заявках по нормативу, мин"
    assert labels["duration-variable.work-min"] == "Время на заявках с поправками, мин"
