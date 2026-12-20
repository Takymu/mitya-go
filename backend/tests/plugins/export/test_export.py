import json
from dataclasses import replace
from pathlib import Path

from planner.kernel.api import StartPoint
from planner.kernel.evaluation import Evaluation, Explanation, Metric
from planner.kernel.messages import message
from planner.kernel.records import Day, Engineer, Event, Order, Plan, Point, Route, Visit
from planner.kernel.settings import VariantParams
from planner.plugins import export

from tests.kernel.fakes import FakeView

DICTIONARIES = Path(export.__file__).parent / "i18n"
RU, EN = (json.loads((DICTIONARIES / f"{lang}.json").read_text(encoding="utf-8")) for lang in ("ru", "en"))
PLAN = Plan(
    id="p1",
    day_id="d1",
    version=3,
    routes={"e1": ("o1", "o2"), "e2": ()},
    params=VariantParams(plugins=("export",)),
    parent_id="p0",
    notes=(message("kernel", "engine.none"),),
    engine="engine-ortools",
    instance_id="abc",
    seed=7,
    time_limit_s=20,
)
PARENT = Plan(id="p0", day_id="d1", version=1, routes={"e1": ("o1",)}, params=VariantParams())
RECORDS = (
    Day("d1", "2026-10-19", "Юго-Восток"),
    PLAN,
    PARENT,
    Engineer("e1", "Иванов", "car", fields={"shift_start": 480, "shift_end": 1080}),
    Engineer("e2", "Петров", "foot"),
    Order("o1", Point(55.76, 37.60, "ул. Мира, 1"), {"window_start": 540, "window_end": 600}),
    Order("o2", Point(55.77, 37.60, "ул. Мира, 2"), {"window_start": 600, "window_end": 720}),
    Order("o3", Point(55.78, 37.60, "ул. Мира, 3")),
    Event("ev1", 600, "order-added", {"order_id": "o3"}),
    Event("ev0", 550, "engineer-delayed", {"engineer_id": "e2", "minutes": 10}),
)
FIRST = Visit("o1", 530, 550, 560, 590, 20, 3400, frozen=True)
EVALUATION = Evaluation(
    routes={
        "e1": Route("e1", (FIRST, Visit("o2", 590, 610, 610, 655, 20, 2600)), distance_m=6000),
        "e2": Route("e2"),
    },
    unassigned=("o3",),
    metrics=(
        Metric("kernel.placed", 2, message("kernel", "metric.placed"), "higher", "count"),
        Metric("kernel.distance", 6000, message("kernel", "metric.distance"), "lower", "m"),
    ),
)
BEFORE = Evaluation(
    routes={"e1": Route("e1", (FIRST,), distance_m=3400)},
    metrics=(
        Metric("kernel.placed", 1, message("kernel", "metric.placed"), "higher", "count"),
        Metric("kernel.distance", 7000, message("kernel", "metric.distance"), "lower", "m"),
    ),
)
NOTES = (
    Explanation(message("toy", "rating"), engineer_id="e1"),
    Explanation(message("toy", "normative"), order_id="o1", engineer_id="e1"),
    Explanation(message("toy", "no-skill"), order_id="o3"),
    Explanation(message("toy", "far"), order_id="o3"),
    Explanation(message("toy", "plan")),
)
TRAVELLED = Route("e1", (Visit("o3", 500, 520, 520, 525, 20, 1000), FIRST))
ACTUAL = {"e1": TRAVELLED}


def translator(dictionary):
    """Перевод своих ключей по словарю плагина; чужие сообщения остаются ключом."""

    def text(found):
        namespace, _, key = found.key.partition(".")
        return dictionary[key] if namespace == "export" else found.key

    return text


def exported(
    plan=PLAN, records=RECORDS, dictionary=RU, actual=ACTUAL, notes=NOTES, ours=EVALUATION, theirs=BEFORE, others=()
):
    def evaluate(routes, changes, only):
        found = [evaluation for plan_routes, evaluation in others if plan_routes == routes]
        return found[0] if found else ours if routes == plan.routes else theirs

    services = {
        "evaluate": evaluate,
        "explain": lambda evaluation: notes,
        "text": translator(dictionary),
        "start_point": lambda engineer: StartPoint(Point(55.70, 37.70, "Офис участка")),
        "actual": lambda: actual,
    }
    return export.as_json(FakeView(records=records, plan=plan, services=services))


def body(**changes):
    return json.loads(exported(**changes).content)


def stop(order_id, address, window, times, km, work_min, explanation):
    arrival, start, finish = times
    return {
        "заявка": order_id,
        "адрес": address,
        "окно": window,
        "прибытие": arrival,
        "начало_работ": start,
        "окончание": finish,
        "пробег_км": km,
        "рабочее_время_мин": work_min,
        "объяснение": explanation,
    }


def test_the_export_keeps_the_report_layout_with_validator_times():
    assert body() == {
        "сценарий": "Юго-Восток",
        "дата": "2026-10-19",
        "исполнители": [
            {
                "исполнитель": "Иванов",
                "транспорт": "автомобиль",
                "смена": "08:00-18:00",
                "пробег_км": 6.0,
                "объяснение": ["toy.rating"],
                "старт": {"lat": 55.70, "lon": 37.70, "address": "Офис участка"},
                "пройденные_прерванные_переезды": [
                    stop("o3", "ул. Мира, 3", "", ("08:40", "08:40", "08:45"), 1.0, 5, ["toy.no-skill", "toy.far"]),
                ],
                "заявки": [
                    stop("o1", "ул. Мира, 1", "09:00-10:00", ("09:10", "09:20", "09:50"), 3.4, 30, ["toy.normative"]),
                    stop("o2", "ул. Мира, 2", "10:00-12:00", ("10:10", "10:10", "10:55"), 2.6, 45, []),
                ],
            }
        ],
        "не_назначены": [{"заявка": "o3", "адрес": "ул. Мира, 3", "причина": "toy.no-skill"}],
        "итого": {
            "задействовано_исполнителей": 1,
            "пробег_по_исполнителям_км": {"e1": 6.0},
            "суммарный_пробег_км": 6.0,
            "назначено_заявок": 2,
            "не_назначено_заявок": 1,
        },
        "сравнение_с_базовым_вариантом": [],
        "сравнение_с_исходным_планом": [
            {"показатель": "kernel.metric.placed", "наш_план": 2, "базовый": 1, "разница": 1},
            {"показатель": "kernel.metric.distance, км", "наш_план": 6.0, "базовый": 7.0, "разница": -1.0},
        ],
        "объяснение": "toy.plan",
        "параметры_расчёта": {"plugins": ["export"], "settings": {}},
        "диагностика": {
            "движок": "engine-ortools",
            "зерно_поиска": 7,
            "лимит_времени_с": 20,
            "экземпляр": "abc",
            "заметки": ["kernel.engine.none"],
        },
        "история_событий": [
            {"id": "ev0", "at": "09:10", "kind": "engineer-delayed", "data": {"engineer_id": "e2", "minutes": 10}},
            {"id": "ev1", "at": "10:00", "kind": "order-added", "data": {"order_id": "o3"}},
        ],
    }


def test_the_file_is_named_after_the_day_plan_and_version():
    found = exported()

    assert (found.filename, found.media_type) == ("plan-2026-10-19-p1-v3.json", "application/json")


def test_a_plan_without_a_parent_has_nothing_to_compare():
    assert body(plan=replace(PLAN, parent_id=None))["сравнение_с_исходным_планом"] == []


def test_an_unknown_transport_keeps_its_own_name():
    scooter = tuple(replace(item, mode="scooter") if isinstance(item, Engineer) else item for item in RECORDS)

    assert body(records=scooter)["исполнители"][0]["транспорт"] == "scooter"


def test_the_keys_stay_russian_and_only_texts_follow_the_language():
    english = body(dictionary=EN)

    assert list(english) == list(body())
    assert english["исполнители"][0]["транспорт"] == "car"


def test_an_interrupted_trip_stays_when_the_order_returns_to_the_same_engineer():
    back = Visit("o2", 500, 510, 510, 510, 10, 2553)

    found = body(actual={"e1": Route("e1", (back, FIRST))})["исполнители"][0]["пройденные_прерванные_переезды"]

    assert [(trip["заявка"], trip["пробег_км"]) for trip in found] == [("o2", 2.55)]


def test_an_engineer_with_only_an_interrupted_trip_is_listed_and_counted():
    found = body(actual={"e2": Route("e2", (Visit("o3", 500, 520, 520, 520, 20, 1000),))})

    assert [row["исполнитель"] for row in found["исполнители"]] == ["Иванов", "Петров"]
    assert found["исполнители"][1]["пройденные_прерванные_переезды"][0]["заявка"] == "o3"
    assert found["итого"]["задействовано_исполнителей"] == 2


def swapped(*changed):
    keys = {(type(item), item.id) for item in changed}
    return (*changed, *(item for item in RECORDS if (type(item), item.id) not in keys))


def test_float_minutes_and_empty_fields_still_give_the_file():
    window = Order("o1", Point(55.76, 37.60, "ул. Мира, 1"), {"window_start": 540.0, "window_end": 600.0})
    shift = Engineer("e1", "Иванов", "car", fields={"shift_start": None, "shift_end": 1080})

    found = body(records=swapped(window, shift))["исполнители"][0]

    assert (found["смена"], found["заявки"][0]["окно"]) == ("", "09:00-10:00")


def test_an_unplaced_order_without_an_explanation_still_has_a_reason():
    plan_only = tuple(note for note in NOTES if note.order_id != "o3")

    assert body(notes=plan_only)["не_назначены"][0]["причина"] == "Не поставлена в этом расчёте"
    assert body(notes=plan_only, dictionary=EN)["не_назначены"][0]["причина"] == "Not placed in this run"


def test_the_comparison_gives_kilometres_as_the_totals_do_and_shares_in_percent():
    share = Metric("kpi-industry.travel-share", 0.11333, message("kpi-industry", "travel-share"), "lower", "share")
    travel = Metric("kernel.time", 90, message("kernel", "metric.time"), "lower", "min")
    distance = Metric("kernel.distance", 1005, message("kernel", "metric.distance"), "lower", "m")
    ours = replace(
        EVALUATION,
        routes={**EVALUATION.routes, "e1": replace(EVALUATION.routes["e1"], distance_m=1005)},
        metrics=(share, travel, distance),
    )
    theirs = replace(
        BEFORE, metrics=(replace(share, value=0.13043), replace(travel, value=100), replace(distance, value=2000))
    )

    found = body(ours=ours, theirs=theirs)

    assert found["сравнение_с_исходным_планом"] == [
        {"показатель": "kpi-industry.travel-share, %", "наш_план": 11.33, "базовый": 13.04, "разница": -1.71},
        {"показатель": "kernel.metric.time, мин", "наш_план": 90, "базовый": 100, "разница": -10},
        {"показатель": "kernel.metric.distance, км", "наш_план": 1.0, "базовый": 2.0, "разница": -0.99},
    ]
    assert found["итого"]["суммарный_пробег_км"] == 1.0


def test_baseline_key_compares_with_the_baseline_plan():
    older = Plan(
        id="b0", day_id="d1", version=1, routes={"e2": ("o1",)}, params=VariantParams(), engine="engine-baseline@1.0.0"
    )
    baseline = replace(older, id="b1", routes={"e2": ("o2",)})
    placed = Metric("kernel.placed", 5, message("kernel", "metric.placed"), "higher", "count")
    others = (
        (older.routes, replace(BEFORE, metrics=(placed,))),
        (baseline.routes, replace(BEFORE, metrics=(replace(placed, value=0),))),
    )

    found = body(records=(*RECORDS, older, baseline), others=others)

    assert found["сравнение_с_базовым_вариантом"] == [
        {"показатель": "kernel.metric.placed", "наш_план": 2, "базовый": 0, "разница": 2},
    ]
    assert [row["базовый"] for row in found["сравнение_с_исходным_планом"]] == [1, 7.0]


BASELINE = Plan(
    id="b1", day_id="d1", version=1, routes={"e2": ("o2",)}, params=VariantParams(), engine="engine-baseline@1.0.0"
)


def test_a_hand_edited_baseline_is_not_the_baseline():
    edited = replace(BASELINE, routes={"e2": ("o1", "o2")}, origin="manual")

    assert body(records=(*RECORDS, edited))["сравнение_с_базовым_вариантом"] == []


def test_the_latest_baseline_is_chosen_by_its_basis_not_by_store_order():
    newer = replace(BASELINE, basis=5)
    redone = replace(BASELINE, id="b0", routes={"e2": ("o1",)}, basis=2)
    placed = Metric("kernel.placed", 0, message("kernel", "metric.placed"), "higher", "count")
    others = (
        (newer.routes, replace(BEFORE, metrics=(placed,))),
        (redone.routes, replace(BEFORE, metrics=(replace(placed, value=5),))),
    )

    found = body(records=(*RECORDS, newer, redone), others=others)

    assert [row["базовый"] for row in found["сравнение_с_базовым_вариантом"]] == [0]
