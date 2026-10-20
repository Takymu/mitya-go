"""Домашние стартовые точки в географии участка."""

from __future__ import annotations

import math
import random

from planner.core.duration import stable_seed
from planner.core.models import Point, Scenario
from planner.core.travel import haversine_km


def synthetic_home(scenario: Scenario, engineer) -> Point | None:
    anchor = engineer.default_start or engineer.start
    if not anchor.has_coords:
        anchor = scenario.office
    if not anchor.has_coords:
        return None
    rng = random.Random(stable_seed(f"home|{engineer.workforce_id}|{engineer.id}"))
    nearby = [o for o in scenario.orders if o.has_coords and 3 <= haversine_km(*anchor.coords, *o.coords) <= 20]
    if nearby:
        target = rng.choice(nearby)
        angle = math.atan2((target.lon - anchor.lon) * math.cos(math.radians(anchor.lat)), target.lat - anchor.lat) + rng.uniform(-0.5, 0.5)
    else:
        angle = rng.uniform(0, 2 * math.pi)
    radius = rng.uniform(3, 15)
    return Point(
        address=f"Дом {engineer.name} (синтетическая точка)",
        lat=anchor.lat + radius * math.cos(angle) / 111.2,
        lon=anchor.lon + radius * math.sin(angle) / (111.2 * max(0.3, math.cos(math.radians(anchor.lat)))),
    )


def prepare_starts(scenario: Scenario, mode: str = "existing", overrides: dict[str, str] | None = None) -> None:
    for engineer in scenario.engineers:
        if engineer.default_start is None:
            engineer.default_start = engineer.start.model_copy(deep=True)
        if engineer.home is None:
            engineer.home = synthetic_home(scenario, engineer)
        selected = (overrides or {}).get(engineer.id, mode)
        if selected == "home":
            if engineer.home is None or not engineer.home.has_coords:
                raise ValueError(f"Для {engineer.name} не задана домашняя точка.")
            engineer.start = engineer.home.model_copy(deep=True)
            engineer.start_mode = "home"
        elif selected == "office":
            engineer.start = scenario.office.model_copy(deep=True)
            engineer.start_mode = "office"
        else:
            engineer.start = (engineer.default_start if engineer.default_start.has_coords else scenario.office).model_copy(deep=True)
            engineer.start_mode = "base" if engineer.start.has_coords and scenario.office.has_coords and engineer.start.coords != scenario.office.coords else "office"
