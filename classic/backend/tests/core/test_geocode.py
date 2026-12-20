"""Геокодер: лестница провайдеров и проверка правдоподобия. Без обращений к сети."""

from __future__ import annotations

import pytest

from planner.core.models import GeocodeQuality
from planner.infra import scenario_store as store
from planner.infra.address import normalize
from planner.infra.geocode import (
    Cache,
    Districts,
    GeoResult,
    _jitter,
    _plausible,
    geocode_one,
    haversine_km,
)

OFFICE_VOSTOK = (55.7006, 37.7623)


def test_haversine_known_distance():
    # Кремль — Останкинская башня, по прямой около 7.5 км.
    assert 7.3 < haversine_km((55.7520, 37.6175), (55.8197, 37.6117)) < 7.8
    assert haversine_km((55.75, 37.61), (55.75, 37.61)) == 0.0



def test_plausible_accepts_moscow_point():
    addr = normalize("Город Москва, ул.Окская, д. 32")
    result = GeoResult(55.70, 37.76, GeocodeQuality.EXACT, "test", "1")
    assert _plausible(result, addr, OFFICE_VOSTOK, None) is None



def test_plausible_rejects_far_from_office():
    addr = normalize("Город Москва, ул.Окская, д. 32")
    result = GeoResult(55.95, 37.20, GeocodeQuality.EXACT, "test", "1")
    assert _plausible(result, addr, OFFICE_VOSTOK, None) is not None



def test_plausible_rejects_outside_region():
    addr = normalize("Город Москва, ул.Окская, д. 32")
    result = GeoResult(59.93, 30.33, GeocodeQuality.EXACT, "test", "1")  # Петербург
    assert "вне Московского региона" in (_plausible(result, addr, None, None) or "")



def test_district_limit_wider_outside_moscow():
    """Подмосковный «район» — целый город, точка в 10 км от центра допустима."""
    moscow = normalize("Город Москва, ул.Окская, д. 32")
    region = normalize("Домодедово, ул.Ильюшина, д. 20")
    centre = (55.44, 37.75)
    point = GeoResult(55.52, 37.79, GeocodeQuality.EXACT, "test", "1")
    assert _plausible(point, region, None, centre) is None
    assert _plausible(point, moscow, None, centre) is not None



def test_jitter_is_deterministic_and_bounded():
    a = _jitter(55.44, 37.75, "адрес")
    b = _jitter(55.44, 37.75, "адрес")
    assert a == b
    assert haversine_km(a, (55.44, 37.75)) <= 0.31
    assert _jitter(55.44, 37.75, "другой адрес") != a



def test_cache_roundtrip(tmp_path):
    cache = Cache(tmp_path / "geo.json")
    result = GeoResult(55.7, 37.6, GeocodeQuality.EXACT, "dadata", "1", "qc_geo=0")
    cache.put("адрес", result)
    cache.save()
    assert Cache(tmp_path / "geo.json").get("адрес") == result



def test_override_wins_over_everything(tmp_path):
    """Ручная правка имеет приоритет и не требует ни сети, ни ключей."""

    class Boom:
        def __getattr__(self, name):
            raise AssertionError("провайдер не должен вызываться при наличии override")

    result, _ = geocode_one(
        "Город Москва, ул.Окская, д. 32",
        "Кузьминки",
        Boom(),  # type: ignore[arg-type]
        Districts(tmp_path / "districts.csv"),
        Cache(tmp_path / "geo.json"),
        overrides={"Город Москва, ул.Окская, д. 32": (55.5, 37.5)},
    )
    assert result.quality is GeocodeQuality.MANUAL
    assert (result.lat, result.lon) == (55.5, 37.5)



def test_cached_value_skips_providers(tmp_path):
    class Boom:
        def __getattr__(self, name):
            raise AssertionError("провайдер не должен вызываться при попадании в кэш")

    cache = Cache(tmp_path / "geo.json")
    cache.put("адрес", GeoResult(55.7, 37.6, GeocodeQuality.EXACT, "dadata", "1"))
    result, _ = geocode_one(
        "адрес", "Кузьминки", Boom(), Districts(tmp_path / "d.csv"), cache  # type: ignore[arg-type]
    )
    assert result.provider == "dadata"
