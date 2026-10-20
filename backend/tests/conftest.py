"""Игрушечный сценарий для модульных тестов ядра."""

from __future__ import annotations

import importlib
import ipaddress
import os
import socket
import tempfile

os.environ.setdefault("PLANNER_RUNTIME_DIR", tempfile.mkdtemp(prefix="planner-tests-"))
os.environ.pop("OSRM_URL", None)

import pytest
from fastapi.testclient import TestClient

from planner.api import lookup, manual, plans, saved, stage2
from planner.api.app import app
from planner.api.store import PlanStore
from planner.core import personnel
from planner.core.models import (
    Engineer,
    Order,
    Point,
    Priority,
    Scenario,
    Skill,
    Transport,
)
from planner.core.validate import Geo

REGIONS = ("demo", "vostok", "yugo-vostok", "yugocentr")
FAST = {"objective": "min_engineers", "time_limit_s": 3}

store_module = importlib.import_module("planner.api.store")
RESOLVE = socket.getaddrinfo

BASE_LAT = 55.700
BASE_LON = 37.700
KM_IN_DEGREES_LON = 1.0 / 63.0


def at_km(east_km: float) -> tuple[float, float]:
    return BASE_LAT, BASE_LON + east_km * KM_IN_DEGREES_LON


def make_order(
    order_id: str,
    east_km: float,
    skill: Skill = Skill.LOCAL,
    window: tuple[str, str] = ("10:00", "18:00"),
    duration: int = 30,
    priority: Priority = Priority.NORMAL,
    required_transport: Transport | None = None,
) -> Order:
    lat, lon = at_km(east_km)
    return Order(
        id=order_id,
        address=f"точка {east_km} км",
        lat=lat,
        lon=lon,
        skill=skill,
        duration_min=duration,
        window_start=window[0],
        window_end=window[1],
        priority=priority,
        required_transport=required_transport,
    )


def make_engineer(
    engineer_id: str,
    skills: list[Skill] | None = None,
    transport: Transport = Transport.CAR,
    shift: tuple[str, str] = ("09:00", "18:00"),
) -> Engineer:
    lat, lon = at_km(0)
    return Engineer(
        id=engineer_id,
        name=f"Инженер {engineer_id}",
        skills=skills or [Skill.LOCAL],
        transport=transport,
        shift_start=shift[0],
        shift_end=shift[1],
        start=Point(address="офис", lat=lat, lon=lon),
    )


def make_scenario(orders: list[Order], engineers: list[Engineer]) -> Scenario:
    lat, lon = at_km(0)
    return Scenario(
        id="toy",
        name="Игрушечный",
        date="2026-08-17",
        office=Point(address="офис", lat=lat, lon=lon),
        orders=orders,
        engineers=engineers,
    )


def local(host: str | bytes | None) -> bool:
    """Имя или адрес этой машины: пустой, localhost, loopback или адрес для привязки на все интерфейсы."""
    name = host.decode() if isinstance(host, bytes) else host
    if name in (None, "", "localhost"):
        return True
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        return False
    return address.is_loopback or address.is_unspecified


def resolve(host, *args, **kwargs):
    """socket.getaddrinfo только для этой машины, иначе ошибка разрешения имени."""
    if not local(host):
        raise socket.gaierror(socket.EAI_NONAME, f"network is off in tests: {host}")
    return RESOLVE(host, *args, **kwargs)


def offline(patch: pytest.MonkeyPatch) -> None:
    """Имена только этой машины и без прокси окружения: прокси на loopback сам разрешил бы имя и вышел наружу."""
    patch.setattr(socket, "getaddrinfo", resolve)
    for name in [name for name in os.environ if name.lower().endswith("_proxy")]:
        patch.delenv(name)


@pytest.fixture(autouse=True, scope="session")
def no_network():
    """Тесты не ходят в интернет: travel-roads и геокодеры включены по умолчанию, а ответ сети не воспроизводим."""
    with pytest.MonkeyPatch.context() as patch:
        from planner.plugins.travel_basic import MANIFEST
        from planner.plugins.travel_transit import MANIFEST as TRANSIT_MANIFEST

        patch.setitem(MANIFEST.settings["properties"]["external_shapes"], "default", False)
        patch.setitem(TRANSIT_MANIFEST.settings["properties"]["external_shapes"], "default", False)
        offline(patch)
        yield


@pytest.fixture
def toy() -> Scenario:
    """Шесть заявок, три инженера с разными навыками и транспортом."""
    orders = [
        make_order("A", 1, Skill.LOCAL, ("10:00", "12:00")),
        make_order("B", 2, Skill.LOCAL, ("10:00", "12:00")),
        make_order("C", 3, Skill.CONNECTION, ("12:00", "14:00"), duration=70),
        make_order("D", 4, Skill.CONNECTION, ("12:00", "14:00"), duration=70),
        make_order("E", 5, Skill.EMERGENCY, ("10:00", "16:00"), duration=80, priority=Priority.URGENT),
        make_order("F", 6, Skill.LOCAL, ("14:00", "16:00"), required_transport=Transport.CAR),
    ]
    engineers = [
        make_engineer("E01", [Skill.LOCAL, Skill.CONNECTION], Transport.FOOT),
        make_engineer("E02", [Skill.CONNECTION, Skill.EMERGENCY], Transport.CAR),
        make_engineer("E03", [Skill.LOCAL], Transport.CAR),
    ]
    return make_scenario(orders, engineers)


@pytest.fixture
def toy_geo(toy: Scenario) -> Geo:
    return Geo(toy)


@pytest.fixture
def isolated_store(tmp_path, monkeypatch) -> PlanStore:
    """Свой PlanStore, каталоги планов, сохранений и отзывов для одного теста."""
    monkeypatch.setattr(store_module, "PLANS_DIR", tmp_path / "plans")
    monkeypatch.setattr(saved, "SAVED_DIR", tmp_path / "saved")
    monkeypatch.setattr(personnel, "PERSONNEL_PATH", tmp_path / "personnel.json")
    storage = PlanStore()
    for module in (store_module, lookup, manual, plans, saved, stage2):
        monkeypatch.setattr(module, "store", storage)
    return storage


@pytest.fixture
def fresh_plan() -> dict:
    """Новый план demo, который стал текущим для участка перед тестом."""
    response = TestClient(app).post("/api/plans", json={"scenario_id": "demo", "params": FAST})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture(autouse=True)
def isolated_shape_caches(tmp_path, monkeypatch):
    """Поставленная геометрия и рабочий кэш не влияют на поддельные сетевые ответы тестов."""
    from planner.core import geometry

    monkeypatch.setattr(geometry, "SHIPPED_SHAPES_DIR", tmp_path / "shipped-shapes")
    monkeypatch.setattr(geometry, "CACHE_DIR", tmp_path / "geometry-cache")
