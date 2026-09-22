"""Сверка с эталонами, снятыми до рефакторинга (docs/REFACTORING.md §9).

Рефакторинг переносит и обобщает код, но не меняет числа. Эти тесты — главная
страховка: они считают то же, что считалось на версии `hackathon-final`,
и сравнивают результат поэлементно.

Если тест покраснел, ответ «перезапишу эталон» неверен. Сначала надо понять,
почему изменилось число, и записать причину в docs/REFACTORING.md §12.
"""

from __future__ import annotations

import os

import pytest

from planner.core.validate import Geo
from planner.ingest import store as scenario_store
from tests.golden import capture


def _available() -> list[str]:
    ids = sorted(
        path.stem.removeprefix("fixed_")
        for path in (capture.DATA_DIR).glob("fixed_*.json")
    )
    return ids


AVAILABLE = _available()
pytestmark = pytest.mark.skipif(not AVAILABLE, reason="эталоны не сняты")


def kept(actual, expected):
    """Часть `actual`, которую можно сравнить с эталоном: только прежние поля.

    Рефакторинг вправе добавить поле (разбивку метрик по классам очерёдности
    на этапе 2d, подробности причины неназначения на 2e), но не вправе
    изменить ни одно прежнее значение и не вправе потерять поле.
    """
    if isinstance(expected, dict):
        assert isinstance(actual, dict), f"ожидался словарь, пришло {actual!r}"
        missing = sorted(set(expected) - set(actual))
        assert not missing, f"пропали поля: {missing}"
        return {key: kept(actual[key], value) for key, value in expected.items()}
    if isinstance(expected, list):
        assert isinstance(actual, list) and len(actual) == len(expected)
        return [kept(a, e) for a, e in zip(actual, expected)]
    return actual


def assert_metrics_kept(actual: dict, expected: dict) -> None:
    assert kept(actual, expected) == expected


@pytest.fixture(scope="module")
def scenarios():
    return {s.id: s for s in scenario_store.load_all()}


@pytest.fixture(autouse=True)
def offline():
    """Эталоны сняты на офлайн-модели; с OSRM расстояния были бы другими."""
    capture.require_offline()


@pytest.mark.parametrize("scenario_id", AVAILABLE)
def test_baseline_is_unchanged(scenarios, scenario_id):
    """Базовый вариант детерминирован целиком — маршруты обязаны совпасть."""
    expected = capture.read(f"baseline_{scenario_id}")
    actual = capture.capture_baseline(scenarios[scenario_id])
    assert_metrics_kept(actual["metrics"], expected["metrics"])
    assert actual["routes"] == expected["routes"]
    assert kept(actual["unassigned"], expected["unassigned"]) == expected["unassigned"]


@pytest.mark.parametrize("scenario_id", AVAILABLE)
def test_validator_replays_the_same_plan(scenarios, scenario_id):
    """Готовое назначение, пересчитанное валидатором: времена, метрики, тексты."""
    expected = capture.read(f"fixed_{scenario_id}")
    actual = capture.replay(scenarios[scenario_id], expected["assignment"])

    assert actual["violations"] == [], "эталонное назначение должно оставаться допустимым"
    assert actual["routes"] == expected["routes"]
    assert_metrics_kept(actual["metrics"], expected["metrics"])
    assert kept(actual["unassigned"], expected["unassigned"]) == expected["unassigned"]


@pytest.mark.parametrize("scenario_id", AVAILABLE)
def test_explanations_are_unchanged(scenarios, scenario_id):
    """Тексты для диспетчера — то, что увидит пользователь, а не только числа."""
    expected = capture.read(f"fixed_{scenario_id}")
    actual = capture.replay(scenarios[scenario_id], expected["assignment"])

    assert actual["explanations"] == expected["explanations"]
    assert actual["route_explanations"] == expected["route_explanations"]
    assert actual["plan_explanation"] == expected["plan_explanation"]


@pytest.mark.parametrize("scenario_id", AVAILABLE)
def test_travel_matrices_are_unchanged(scenarios, scenario_id):
    expected = capture.read(f"travel_{scenario_id}")
    assert capture.capture_travel(scenarios[scenario_id]) == expected


@pytest.mark.parametrize("scenario_id", AVAILABLE)
def test_geo_indexes_points_the_same_way(scenarios, scenario_id):
    """Порядок точек: заявки, потом офис, потом выездные базы.

    Индексация — не метрика, но на ней держатся и матрицы, и перепланирование
    (`remap_starts`), и однажды она уже ломалась при добавлении срочной заявки.
    """
    scenario = scenarios[scenario_id]
    geo = Geo(scenario)
    assert geo.job_ids == [o.id for o in scenario.jobs]
    assert geo.base_index == len(scenario.jobs)
    assert geo.travel.size == capture.read(f"travel_{scenario_id}")["size"]


@pytest.mark.skipif(
    not os.environ.get("PLANNER_GOLDEN_SLOW"),
    reason="коридоры оптимизатора: три прогона по 20 с на сценарий, PLANNER_GOLDEN_SLOW=1",
)
@pytest.mark.parametrize("scenario_id", AVAILABLE)
def test_optimizer_stays_within_the_corridor(scenarios, scenario_id):
    """Оптимизатор недетерминирован, поэтому сверяемся с границами, а не с числом."""
    corridors = capture.read("corridors")[scenario_id]
    actual = capture.capture_corridor(scenarios[scenario_id])
    for objective, bounds in corridors.items():
        got = actual[objective]
        assert got["assigned_min"] >= bounds["assigned_min"], f"{objective}: стали назначать меньше"
        assert got["workers_used_max"] <= bounds["workers_used_max"], (
            f"{objective}: стали занимать больше инженеров"
        )
        assert got["distance_total_km_max"] <= bounds["distance_total_km_max"] * 1.03, (
            f"{objective}: пробег вырос больше чем на 3%"
        )
