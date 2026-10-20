from dataclasses import replace

import pytest
from planner.kernel.changes import Put
from planner.kernel.records import Engineer, Event, Order, Point, StatusFact

from tests.plugins.time_windows.kernel import (
    CLOCK,
    DAY,
    DISPATCHER,
    compute,
    make_runtime,
    view_of,
)

CAR = Engineer(id="e1", name="Иванов", mode="car", fields={"skills": ["connection", "local"]})
FOOT = Engineer(id="e2", name="Петров", mode="foot", fields={"skills": ["local"]})
CONNECTION = Order(
    id="o1",
    point=Point(55.76, 37.60),
    fields={"skill": "connection", "work_type": "Подключение", "hd_type": "Конвергенция абонента"},
)
LOCAL = Order(
    id="o2",
    point=Point(55.77, 37.60),
    fields={"skill": "local", "work_type": "Ремонт", "hd_type": "TVE/ENT. Замена приставки техником"},
)
BY_CAR = Order(
    id="o3", point=Point(55.78, 37.60), fields={"skill": "local", "required_mode": "car", "equipment": {"stb": 1}}
)
STOCK = {"router": 4, "stb": 2}


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    return make_runtime(tmp_path, monkeypatch, (CAR, FOOT), (CONNECTION, LOCAL, BY_CAR))


def allowed(view):
    return {spec.id: spec.allowed for spec in view.instance().orders}


def test_only_engineers_with_the_skill_and_the_required_transport_may_serve_an_order(runtime):
    assert allowed(view_of(runtime)) == {"o1": ("e1",), "o2": ("e1", "e2"), "o3": ("e1",)}


def test_an_order_needs_equipment_by_the_rules_or_from_its_data_and_each_crew_takes_the_morning_stock(runtime):
    instance = view_of(runtime).instance()

    assert {spec.id: spec.demand for spec in instance.orders} == {"o1": {"router": 1}, "o2": {"stb": 1}, "o3": {"stb": 1}}
    assert {spec.id: spec.capacity for spec in instance.routes} == {"e1": STOCK, "e2": STOCK}


def test_equipment_spent_on_a_started_visit_is_gone_for_the_rest_of_the_day(runtime):
    runtime.store.apply(DAY.id, DISPATCHER, "field", [Put(StatusFact("e1", "o1", "started", 36_000))], CLOCK)

    instance = view_of(runtime, at_s=36_600).instance()

    assert {spec.id: spec.capacity for spec in instance.routes}["e1"] == {"router": 3, "stb": 2}


def test_the_dispatcher_can_plan_without_equipment(runtime):
    instance = view_of(runtime, {"skills-equipment": {"equipment": False}}).instance()

    assert all(not spec.demand for spec in instance.orders) and all(not spec.capacity for spec in instance.routes)


EMERGENCY = Order(id="o4", point=Point(55.79, 37.60), fields={"skill": "emergency"})
ON_FOOT = Order(id="o5", point=Point(55.80, 37.60), fields={"skill": "connection", "required_mode": "foot"})
ROUTERS = Order(id="o6", point=Point(55.81, 37.60), fields={"skill": "connection", "equipment": {"router": 5}})


@pytest.fixture
def hard(tmp_path, monkeypatch):
    return make_runtime(tmp_path, monkeypatch, (CAR, FOOT), (CONNECTION, BY_CAR, EMERGENCY, ON_FOOT, ROUTERS))


def lines(view, routes, topic=None):
    found = view.explain(view.evaluate(routes))
    return [(line.order_id, view.text(line.message)) for line in found if topic in (None, line.topic)]


def test_an_unplaced_order_names_the_missing_skill_transport_or_equipment(hard):
    view = view_of(hard)

    assert lines(view, {}) == [
        ("o4", "Ни у одного инженера нет навыка «Аварийные работы»"),
        ("o5", "Заявке нужен транспорт «пешком», а у инженеров с нужным навыком его нет"),
        ("o6", "Для заявки нужно взять роутер ×5, а бригада столько с собой не берёт: нужно увеличить утренний запас"),
    ]


def test_a_placed_order_shows_the_skill_and_the_transport_it_needed(hard):
    view = view_of(hard)

    assert [line for line in lines(view, {"e1": ["o1", "o3"]}, "skills") if line[0] in ("o1", "o3")] == [
        ("o1", "Навык «Подключение и дозаказы» есть у инженера"),
        ("o3", "Навык «Локальные работы» есть у инженера"),
        ("o3", "Транспорт «автомобиль» подходит заявке"),
    ]


def test_an_equipment_shortage_names_the_equipment_from_the_data(hard):
    view = view_of(hard)

    assert lines(view, {"e1": ["o6"]}, "equipment") == [("o6", "«роутер» нужен 5-й раз, а утром взято 4")]


def test_without_equipment_an_unplaced_order_does_not_blame_the_stock(hard):
    view = view_of(hard, {"skills-equipment": {"equipment": False}})

    assert [order_id for order_id, _ in lines(view, {})] == ["o4", "o5"]


def test_a_visit_given_to_the_wrong_engineer_claims_only_what_he_has(hard):
    view = view_of(hard)

    placed = [line for line in lines(view, {"e2": ["o3", "o1"]}, "skills") if line[0] in ("o1", "o3")]

    assert placed == [("o3", "Навык «Локальные работы» есть у инженера")]


def test_an_equipment_shortage_after_a_started_visit_counts_from_the_morning_stock(hard):
    hard.store.apply(DAY.id, DISPATCHER, "field", [Put(StatusFact("e1", "o1", "started", 36_000))], CLOCK)
    view = view_of(hard, at_s=36_600)

    assert lines(view, {"e1": ["o1", "o6"]}, "equipment") == [("o6", "«роутер» нужен 6-й раз, а утром взято 4")]


def test_an_equipment_shortage_reads_right_in_english(tmp_path, monkeypatch):
    boxes = Order(id="o7", point=Point(55.82, 37.60), fields={"skill": "connection", "equipment": {"stb": 3}})
    view = replace(view_of(make_runtime(tmp_path, monkeypatch, (CAR,), (boxes,))), lang="en")

    assert lines(view, {"e1": ["o7"]}, "equipment") == [("o7", "“ТВ-приставка”: 3 needed, 2 taken in the morning")]


def test_an_order_whose_skilled_engineers_are_off_for_the_day_says_so(hard):
    off = Event(id="ev1", at=600, kind="engineer-unavailable", data={"engineer_id": "e1"})
    hard.store.apply(DAY.id, DISPATCHER, "dispatcher", [Put(off)], CLOCK)
    view = view_of(hard, at_s=36_600)

    assert [line for line in lines(view, {}, "skills") if line[0] in ("o1", "o4")] == [
        ("o1", "Инженеры с навыком «Подключение и дозаказы» сегодня больше не работают"),
        ("o4", "Ни у одного инженера нет навыка «Аварийные работы»"),
    ]


def test_the_english_dictionary_formats_the_equipment_quantity(hard):
    view = replace(view_of(hard), lang="en")

    assert [line for line in lines(view, {}, "skills") if line[0] == "o6"] == [
        ("o6", "The order needs 5 × роутер, and a crew does not carry that much: the morning stock has to grow")
    ]


def test_a_broken_equipment_file_keeps_skills_and_transport_and_says_so_in_the_plan(tmp_path, monkeypatch):
    broken = {"skills-equipment": {"config": "config/missing.yaml"}}
    runtime = make_runtime(tmp_path, monkeypatch, (CAR, FOOT), (CONNECTION, LOCAL, BY_CAR), deployed=broken)

    outcome = compute(runtime)

    assert allowed(view_of(runtime)) == {"o1": ("e1",), "o2": ("e1", "e2"), "o3": ("e1",)}
    assert all(not spec.demand for spec in outcome.instance.orders)
    assert [note.key for note in outcome.plan.notes if note.key.startswith("skills-equipment.")] == [
        "skills-equipment.no-config"
    ]
