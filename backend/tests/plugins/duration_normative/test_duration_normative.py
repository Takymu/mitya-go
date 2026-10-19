import math

import pytest
from planner.kernel.runtime import commands

from tests.plugins.duration_normative.kernel import (
    DISPATCHER,
    NORMATIVE,
    SOLVING,
    compute,
    make_runtime,
    order,
    view_of,
)

ORDERS = (
    order("given", work_type="Подключение", hd_type="Конвергенция абонента", duration_min=95),
    order("connection", work_type="Подключение", hd_type="Конвергенция абонента"),
    order("accident", work_type="Глобальная проблема", hd_type="Авария на узле"),
    order("information", work_type="Глобальная проблема", hd_type="Информация"),
    order("extra", work_type="Дозаказ", hd_type=""),
    order("unknown", work_type="Неведомый тип", hd_type="Что-то новое"),
    order("by-hd-only", hd_type="Заявка на подключение"),
)


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    return make_runtime(tmp_path, monkeypatch, ORDERS)


def by_id(order_id):
    return next(item for item in ORDERS if item.id == order_id)


def test_the_duration_given_in_the_data_wins_over_the_normative(runtime):
    assert view_of(runtime, NORMATIVE).duration(by_id("given")) == 95


@pytest.mark.parametrize(
    ("order_id", "minutes"),
    [("connection", 70), ("accident", 80), ("information", 30), ("extra", 20), ("unknown", 30), ("by-hd-only", 70)],
)
def test_without_a_given_duration_the_first_matching_normative_applies(runtime, order_id, minutes):
    assert view_of(runtime, NORMATIVE).duration(by_id(order_id)) == minutes


@pytest.mark.parametrize(
    "fields",
    [{"work_type": 5}, {"work_type": math.nan}, {"hd_type": [1]}, {"duration_min": True}],
    ids=["number", "nan", "list", "bool-duration"],
)
def test_a_field_value_of_another_type_counts_as_missing(runtime, fields):
    assert view_of(runtime, NORMATIVE).duration(order("odd", **fields)) == 30


def test_another_plugin_gets_the_work_and_documents_split_of_the_normative(runtime):
    split = view_of(runtime, NORMATIVE).query("normatives", "norm", {"order_id": "connection"})

    assert split == {"name": "Подключение клиентов Базовая", "tech_min": 60, "docs_min": 10}


@pytest.mark.parametrize("order_id", ["given", "missing"])
def test_there_is_no_split_when_the_duration_is_not_the_normative_one(runtime, order_id):
    assert view_of(runtime, NORMATIVE).query("normatives", "norm", {"order_id": order_id}) is None


def test_an_order_without_a_work_type_gets_no_split_to_scale(runtime):
    assert view_of(runtime, NORMATIVE).query("normatives", "norm", {"order_id": "by-hd-only"}) is None


def test_the_new_order_form_gets_one_line_per_work_type(runtime):
    answer = commands.ask(runtime, "duration-normative.work-types", {}, DISPATCHER)

    assert [(item["work_type"], item["duration_min"]) for item in answer] == [
        ("Глобальная проблема", 80),
        ("Подключение", 70),
        ("Дозаказ", 20),
        ("Локальная заявка", 30),
    ]


def test_the_order_card_names_the_normative_or_the_order_data(runtime):
    outcome = compute(runtime, (*NORMATIVE, *SOLVING))
    view = view_of(runtime, (*NORMATIVE, *SOLVING))

    lines = {line.order_id: view.text(line.message) for line in view.explain(outcome.evaluation) if line.topic == "duration"}

    assert lines["given"] == "Длительность 95 мин из данных заявки"
    assert lines["accident"] == "Норматив «Аварий на ТКД»: 80 мин работ + 0 мин документов"
    assert lines["by-hd-only"] == "Норматив «Подключение клиентов Базовая»: 60 мин работ + 10 мин документов"
    assert len(lines) == len(ORDERS)
