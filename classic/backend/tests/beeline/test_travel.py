"""Модель времени в пути (DESIGN.md §5)."""

from __future__ import annotations

import pytest

from planner_beeline.models import Transport
from planner.core.travel import (
    DETOUR_CALIBRATION,
    TravelModel,
    describe,
    detour_factor,
    haversine_km,
)
from planner_beeline.travel import POLICY, PROFILES


def test_profiles_are_monotonic():
    for transport, profile in PROFILES.items():
        previous = -1.0
        for km in (0.5, 1, 2, 3, 5, 10, 20, 40, 91):
            value = profile.minutes(km)
            assert value > previous, transport
            previous = value



def test_car_matches_the_official_travel_norm():
    """Норматив «дорога до клиента» — 20 мин; типичный переезд внутри района 3–5 км."""
    car = PROFILES[Transport.CAR]
    assert 12 <= car.minutes(3) <= 20
    assert 15 <= car.minutes(5) <= 25



def test_long_trip_uses_highway_speed():
    """До Каширы 91 км: с единой городской скоростью вышло бы четыре часа."""
    minutes = PROFILES[Transport.CAR].minutes(91)
    assert 90 <= minutes <= 150



def test_public_transport_is_slower_than_car_but_reaches_far():
    car = PROFILES[Transport.CAR].minutes(91)
    public = PROFILES[Transport.PUBLIC].minutes(91)
    assert car < public < 240



def test_walking_far_is_effectively_impossible():
    """Пешеход до Каширы идёт двадцать часов — такие заявки честно станут недостижимыми."""
    assert PROFILES[Transport.FOOT].minutes(91) > 12 * 60



def test_short_hops_have_realistic_overhead():
    """На 500 метрах пешком быстрее автомобиля и общественного транспорта."""
    assert PROFILES[Transport.FOOT].minutes(0.5) <= PROFILES[Transport.CAR].minutes(0.5)
    assert PROFILES[Transport.FOOT].minutes(0.5) < PROFILES[Transport.PUBLIC].minutes(0.5)
