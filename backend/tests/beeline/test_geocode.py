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


@pytest.fixture(scope="module")
def scenarios():
    from planner_beeline.paths import SCENARIOS_DIR

    data = {s.id: s for s in store.load_all(SCENARIOS_DIR)}
    if not data:
        pytest.skip("сценарии ещё не собраны: python -m planner.cli build && ... geocode")
    return data



def test_every_job_has_coordinates(scenarios):
    for scenario in scenarios.values():
        assert scenario.base.has_coords, scenario.id
        for job in scenario.jobs:
            assert job.has_coords, f"{scenario.id}/{job.id}"
            assert job.geocode_quality is not GeocodeQuality.NONE



def test_coordinates_are_in_moscow_region(scenarios):
    for scenario in scenarios.values():
        for job in scenario.jobs:
            assert 54.2 <= job.lat <= 56.95, f"{job.id}: {job.lat}"
            assert 35.1 <= job.lon <= 40.3, f"{job.id}: {job.lon}"



def test_geocoding_quality_is_high(scenarios):
    jobs = [o for s in scenarios.values() for o in s.jobs]
    exact = sum(
        1 for o in jobs if o.geocode_quality in (GeocodeQuality.EXACT, GeocodeQuality.MANUAL)
    )
    assert exact / len(jobs) >= 0.90, f"точных только {exact}/{len(jobs)}"



def test_moscow_regions_are_compact(scenarios):
    """Восток и Югоцентр целиком в городе — признак, что геокодинг не разъехался."""
    for region in ("vostok", "yugocentr"):
        scenario = scenarios[region]
        far = [
            o
            for o in scenario.jobs
            if haversine_km(o.coords, scenario.base.coords) > 25
        ]
        assert not far, f"{region}: {[o.id for o in far]}"



def test_yugo_vostok_has_distant_jobs(scenarios):
    """У Юго-Востока есть Домодедово, Кашира и Ступино — это влияет на достижимость."""
    scenario = scenarios["yugo-vostok"]
    far = [o for o in scenario.jobs if haversine_km(o.coords, scenario.base.coords) > 25]
    assert len(far) >= 15
