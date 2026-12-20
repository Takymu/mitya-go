"""Записи модели парковки: зоны, конфигурация, парковки и кандидаты у адреса, с разбором входных файлов."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from statistics import fmean

import yaml

STREET = "street"
LOT = "lot"
MAX_PARKINGS = 20_000
MAX_SLOTS = 1_000
EARTH_KM = 6371.0


@dataclass(frozen=True)
class Zone:
    """Зона города с синтетическим профилем медианной занятости по времени суток."""

    name: str
    upto_km: float
    attempt_min: float
    street_walk_m: float
    profile: tuple[tuple[int, float], ...]

    def occupancy(self, hour: int) -> float:
        """Средняя доля занятых мест за час дня."""
        return fmean(self.at_minute(minute) for minute in range(hour % 24 * 60, hour % 24 * 60 + 60))

    def at_minute(self, minute: int) -> float:
        """Доля занятых мест в минуту дня по ступенчатому профилю."""
        return [share for start, share in self.profile if start <= minute][-1]


@dataclass(frozen=True)
class ParkingConfig:
    """Константы модели парковки."""

    center: tuple[float, float]
    max_attempts: int
    max_walk_m: float
    candidate_limit: int
    walk_detour: float
    walk_speed_kmh: float
    street_slots: int
    zones: tuple[Zone, ...]

    def zone_at(self, lat: float, lon: float) -> Zone:
        """Зона по расстоянию от центра города."""
        km = haversine_km(*self.center, lat, lon)
        return next((zone for zone in self.zones if km <= zone.upto_km), self.zones[-1])

    def walk_min(self, walk_m: float) -> float:
        """Минуты пешком на walk_m метров."""
        return walk_m / (self.walk_speed_kmh * 1000.0 / 60.0)


@dataclass(frozen=True)
class Parking:
    """Место стоянки: парковка из списка или участок улицы у адреса."""

    id: str
    lat: float
    lon: float
    slots: int
    kind: str = LOT


@dataclass(frozen=True)
class Candidate:
    """Парковка-кандидат и пеший путь от неё до адреса."""

    parking: Parking
    walk_m: float


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Расстояние по дуге большого круга в километрах."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi, dlmb = phi2 - phi1, math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlmb / 2) ** 2
    return 2 * EARTH_KM * math.asin(math.sqrt(a))


def hhmm_to_min(text: str) -> int:
    """Минута дня из строки ЧЧ:ММ."""
    hours, minutes = text.split(":")
    return int(hours) * 60 + int(minutes)


def parse_zone(raw: dict) -> Zone:
    """Зона из записи конфигурации с проверкой профиля."""
    name = str(raw["name"])
    profile = tuple(sorted((hhmm_to_min(str(start)), float(share)) for start, share in raw["occupancy"].items()))
    if not profile or profile[0][0] != 0:
        raise ValueError(f"профиль занятости зоны {name} должен начинаться с 00:00")
    if not all(0.0 <= share <= 1.0 for _, share in profile):
        raise ValueError(f"доли занятости зоны {name} должны быть от 0 до 1")
    zone = Zone(
        name=name,
        upto_km=float(raw["upto_km"]),
        attempt_min=float(raw["attempt_min"]),
        street_walk_m=float(raw["street_walk_m"]),
        profile=profile,
    )
    if zone.attempt_min < 0 or zone.street_walk_m < 0:
        raise ValueError(f"зона {name}: минуты попытки и пеший путь не меньше 0")
    return zone


def parse_config(raw: dict) -> ParkingConfig:
    """Конфигурация из разобранного YAML."""
    config = ParkingConfig(
        center=(float(raw["center"]["lat"]), float(raw["center"]["lon"])),
        max_attempts=int(raw["max_attempts"]),
        max_walk_m=float(raw["max_walk_m"]),
        candidate_limit=int(raw["candidate_limit"]),
        walk_detour=float(raw["walk_detour"]),
        walk_speed_kmh=float(raw["walk_speed_kmh"]),
        street_slots=int(raw["street_slots"]),
        zones=tuple(sorted((parse_zone(item) for item in raw["zones"]), key=lambda zone: zone.upto_km)),
    )
    if config.max_attempts < 1 or config.candidate_limit < 0 or config.walk_speed_kmh <= 0:
        raise ValueError("число попыток не меньше 1, число кандидатов не меньше 0, скорость шага больше 0")
    if not config.zones or not 1 <= config.street_slots <= MAX_SLOTS:
        raise ValueError(f"нужна хотя бы одна зона и от 1 до {MAX_SLOTS} мест на улице")
    if config.walk_detour < 1.0 or config.max_walk_m < 0:
        raise ValueError("коэффициент пешего обхода не меньше 1, предел пешего пути не меньше 0")
    return config


def load_config(path: Path) -> ParkingConfig:
    """Конфигурация из data/config/parking.yaml."""
    return parse_config(yaml.safe_load(path.read_text(encoding="utf-8")))


def parse_parking(raw: dict) -> Parking:
    """Парковка из записи входного списка с проверкой полей."""
    parking = Parking(
        id=str(raw["id"]),
        lat=float(raw["lat"]),
        lon=float(raw["lon"]),
        slots=int(raw["slots"]),
        kind=str(raw.get("kind", LOT)),
    )
    if not (-90.0 <= parking.lat <= 90.0 and -180.0 <= parking.lon <= 180.0):
        raise ValueError(f"парковка {parking.id}: координаты вне диапазона")
    if not 1 <= parking.slots <= MAX_SLOTS:
        raise ValueError(f"парковка {parking.id}: мест должно быть от 1 до {MAX_SLOTS}")
    return parking


def load_parkings(path: Path) -> tuple[Parking, ...]:
    """Входной список парковок из JSON вида {"parkings": [...]}."""
    try:
        items = json.loads(path.read_text(encoding="utf-8"))["parkings"]
        if len(items) > MAX_PARKINGS:
            raise ValueError(f"парковок {len(items)}, предел {MAX_PARKINGS}")
        parkings = tuple(parse_parking(item) for item in items)
    except (KeyError, TypeError, OverflowError) as error:
        raise ValueError(f"{path.name}: неверная запись списка парковок ({error!r})") from error
    if len({parking.id for parking in parkings}) != len(parkings):
        raise ValueError("в списке повторяются id парковок")
    return parkings


def street_candidate(config: ParkingConfig, lat: float, lon: float) -> Candidate:
    """Стоянка на улице у адреса с пешим путём по зоне."""
    parking = Parking(id=f"{STREET}:{lat:.5f},{lon:.5f}", lat=lat, lon=lon, slots=config.street_slots, kind=STREET)
    return Candidate(parking, config.zone_at(lat, lon).street_walk_m)


def candidates(config: ParkingConfig, lat: float, lon: float, parkings: tuple[Parking, ...]) -> tuple[Candidate, ...]:
    """Ближайшие парковки в пешей доступности и улица, по длине пешего пути."""
    near = (
        Candidate(parking, haversine_km(lat, lon, parking.lat, parking.lon) * 1000.0 * config.walk_detour)
        for parking in parkings
    )
    reachable = sorted(
        (item for item in near if item.walk_m <= config.max_walk_m), key=lambda item: (item.walk_m, item.parking.id)
    )
    found = [*reachable[: config.candidate_limit], street_candidate(config, lat, lon)]
    return tuple(sorted(found, key=lambda item: item.walk_m))
