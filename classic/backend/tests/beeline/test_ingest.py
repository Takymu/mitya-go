"""Проверки адаптера выгрузки на реальных файлах из data/beeline/raw (DESIGN.md §16, шаг 1)."""

from __future__ import annotations

import collections

import pytest

from planner_beeline.models import Priority, Skill
from planner_beeline import ingest as beeline
from planner_beeline.normatives import classify
from planner_beeline.paths import RAW_DIR

EXPECTED = {
    "vostok": {"jobs": 66, "brigades": 12, "cancelled": 6},
    "yugo-vostok": {"jobs": 83, "brigades": 12, "cancelled": 10},
    "yugocentr": {"jobs": 56, "brigades": 11, "cancelled": 5},
}


@pytest.fixture(scope="module")
def scenarios():
    if not RAW_DIR.is_dir():
        pytest.skip("нет data/beeline/raw с выгрузкой билайна")
    return {s.id: s for s in beeline.load_all()}


def test_all_regions_load(scenarios):
    assert set(scenarios) == set(EXPECTED)


@pytest.mark.parametrize("region", sorted(EXPECTED))
def test_job_counts(scenarios, region):
    assert len(scenarios[region].jobs) == EXPECTED[region]["jobs"]


@pytest.mark.parametrize("region", sorted(EXPECTED))
def test_office_found(scenarios, region):
    base = scenarios[region].base.address
    assert base, "адрес офиса обязателен: это стартовая точка всех инженеров"
    assert "осква" in base or "Симферопольск" in base


@pytest.mark.parametrize("region", sorted(EXPECTED))
def test_control_attached(scenarios, region):
    scenario = scenarios[region]
    assert len(beeline.control_brigades(scenario)) == EXPECTED[region]["brigades"]
    assert len(beeline.cancelled_jobs(scenario)) == EXPECTED[region]["cancelled"]


@pytest.mark.parametrize("region", sorted(EXPECTED))
def test_every_job_has_required_fields(scenarios, region):
    for job in scenarios[region].jobs:
        assert job.id.startswith(("V-", "YV-", "YC-"))
        assert job.external_id.isdigit()
        assert job.address
        assert job.service_min > 0
        assert job.window_start_min < job.window_end_min


@pytest.mark.parametrize("region", sorted(EXPECTED))
def test_same_date_everywhere(scenarios, region):
    assert scenarios[region].date == "2026-08-17"


def test_ids_are_unique_and_ordered(scenarios):
    for scenario in scenarios.values():
        ids = [o.id for o in scenario.jobs]
        assert len(set(ids)) == len(ids)
        # Порядок строк файла = «порядок поступления» для базового варианта (ТЗ §2.3).
        assert ids == sorted(ids)


def test_midnight_window_parsed(scenarios):
    """Аварии Юго-Востока записаны окном 0:01–23:59 — час без ведущего нуля."""
    day_long = [o for o in scenarios["yugo-vostok"].jobs if o.window_end == "23:59"]
    assert len(day_long) == 11
    assert all(o.priority is Priority.URGENT for o in day_long)


def test_incidents_get_an_arrival_time(scenarios):
    """Суточное окно — это срок обязательства, а не разрешение начать с полуночи.

    Эксперты (п.5): «начало выполнения аварийной заявки определяется временем
    её фактического поступления». Времени в выгрузке нет, поэтому оно
    расставляется детерминированно по рабочему дню.
    """
    incidents = [
        o for o in scenarios["yugo-vostok"].jobs if o.attributes.get("reported_at")
    ]
    assert len(incidents) == 11
    for job in incidents:
        assert job.window_start == job.attributes["reported_at"]
        assert "09:00" <= job.window_start <= "19:00"
        assert job.window_start != "00:01"


def test_incident_times_are_reproducible():
    """Демонстрация должна повторяться: время поступления не случайно от запуска."""
    from planner_beeline.ingest import REGION_BY_ID, find_region_files, load_region

    spec = REGION_BY_ID["yugo-vostok"]
    synthetic, control = find_region_files(spec)
    first = load_region(synthetic, control, spec=spec)
    second = load_region(synthetic, control, spec=spec)
    assert [o.window_start for o in first.jobs] == [o.window_start for o in second.jobs]


def test_optional_connection_column(scenarios):
    """Колонка «Подключение» (FMC/FTTB) есть только у Востока — остальные не должны падать."""
    assert any("connection" in o.attributes for o in scenarios["vostok"].jobs)
    assert all("connection" not in o.attributes for o in scenarios["yugocentr"].jobs)


def test_skill_distribution(scenarios):
    counts = collections.Counter(o.skill for o in scenarios["vostok"].jobs)
    assert counts == {Skill.CONNECTION: 37, Skill.LOCAL: 21, Skill.EMERGENCY: 8}


def test_durations_follow_normatives(scenarios):
    """Длительность = тех. работы + документы из «Нормативы.xlsx», без компонента дороги."""
    by_type = {
        ("Подключение", ""): 70,
        ("Дозаказ", ""): 20,
        ("Локальная заявка", ""): 30,
        ("Глобальная проблема", "Авария"): 80,
        ("Глобальная проблема", "Информация"): 30,
    }
    for (work_type, hd), expected in by_type.items():
        assert classify(work_type, hd).service_min == expected


def test_emergency_is_urgent_but_information_is_not():
    assert classify("Глобальная проблема", "Авария").priority is Priority.URGENT
    assert classify("Глобальная проблема", "Информация").priority is Priority.NORMAL
    assert classify("Глобальная проблема", "Информация").skill is Skill.EMERGENCY


def test_unknown_type_falls_back_to_local():
    norm = classify("Неведомый тип", "Что-то новое")
    assert norm.skill is Skill.LOCAL
    assert norm.service_min == 30


def test_region_guessed_from_filename():
    """«Юго-восток» не должен определяться как «Восток» по подстроке."""
    synthetic, _ = beeline.find_region_files(beeline.REGION_BY_ID["yugo-vostok"])
    assert beeline._guess_spec(synthetic).id == "yugo-vostok"
