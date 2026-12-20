"""Игрушечный сценарий для тестов ядра — на игрушечной предметной области.

Тесты ядра не знают ни одного слова билайна и проходят без его пакета
(docs/REFACTORING.md §7, этап 3). Предметная область описана в
`toy_domain.yaml` и регистрируется в реестре ядра вручную, как это сделал
бы встраивающий ядро сервис.

Координаты подобраны так, чтобы расстояния были предсказуемыми:
точки лежат на одной широте с шагом примерно 1 км по долготе.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from planner.core import registry
from planner.core.models import Point, Scenario
from planner.core.validate import Geo
from planner_generic import GenericJob, GenericWorker, load

TOY = load(Path(__file__).with_name("toy_domain.yaml"))


@pytest.fixture(autouse=True)
def toy_domain():
    """Игрушечная область видна только тестам ядра: в общем прогоне
    с тестами билайна она не должна делать выбор области неоднозначным."""
    registry.register(TOY)
    yield TOY
    registry.unregister(TOY.id)

BASE_LAT = 55.700
BASE_LON = 37.700
KM_IN_DEGREES_LON = 1.0 / 63.0  # на широте Москвы 1° долготы ≈ 63 км


def at_km(east_km: float) -> tuple[float, float]:
    return BASE_LAT, BASE_LON + east_km * KM_IN_DEGREES_LON


def make_job(
    job_id: str,
    east_km: float,
    capability: str | None = "local",
    window: tuple[str, str] = ("10:00", "18:00"),
    duration: int = 30,
    priority_class: str | None = None,
    required_mode: str | None = None,
    needs: dict[str, int] | None = None,
) -> GenericJob:
    lat, lon = at_km(east_km)
    return GenericJob(
        id=job_id,
        address=f"точка {east_km} км",
        lat=lat,
        lon=lon,
        capability=capability,
        service_min=duration,
        window_start=window[0],
        window_end=window[1],
        priority_class=priority_class,
        required_mode=required_mode,
        needs=needs or {},
    )


def make_worker(
    worker_id: str,
    capabilities: list[str] | None = None,
    mode: str = "car",
    shift: tuple[str, str] = ("09:00", "18:00"),
    stock: dict[str, int] | None = None,
) -> GenericWorker:
    lat, lon = at_km(0)
    return GenericWorker(
        id=worker_id,
        name=f"Мастер {worker_id}",
        capabilities=capabilities or ["local"],
        mode=mode,
        available_from=shift[0],
        available_to=shift[1],
        start=Point(address="мастерская", lat=lat, lon=lon),
        stock=stock or {},
    )


def make_scenario(jobs, workers) -> Scenario:
    lat, lon = at_km(0)
    return Scenario(
        id="toy",
        domain=TOY.id,
        name="Игрушечный",
        date="2026-08-17",
        base=Point(address="мастерская", lat=lat, lon=lon),
        jobs=jobs,
        workers=workers,
    )


@pytest.fixture
def toy() -> Scenario:
    """Шесть вызовов, три мастера с разными допусками и транспортом."""
    jobs = [
        make_job("A", 1, "local", ("10:00", "12:00")),
        make_job("B", 2, "local", ("10:00", "12:00")),
        make_job("C", 3, "connection", ("12:00", "14:00"), duration=70),
        make_job("D", 4, "connection", ("12:00", "14:00"), duration=70),
        make_job("E", 5, "emergency", ("10:00", "16:00"), duration=80, priority_class="emergency"),
        make_job("F", 6, "local", ("14:00", "16:00"), required_mode="car"),
    ]
    workers = [
        make_worker("E01", ["local", "connection"], "foot"),
        make_worker("E02", ["connection", "emergency"], "car"),
        make_worker("E03", ["local"], "car"),
    ]
    return make_scenario(jobs, workers)


@pytest.fixture
def toy_geo(toy: Scenario) -> Geo:
    return Geo(toy)
