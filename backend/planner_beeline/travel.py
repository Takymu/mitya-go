"""Как передвигаются инженеры: скорости по типам транспорта (ТЗ §2.4.1).

Сами числа и их обоснование — в `domain.yaml`: это данные, а не код.
Отсюда их берут ядро (через `DOMAIN.travel`) и тесты скоростей.
"""

from __future__ import annotations

from planner.core.travel import TravelPolicy, TravelProfile
from planner_beeline.spec import SPEC
from planner_generic.domain import travel

POLICY: TravelPolicy = travel(SPEC)
PROFILES: dict[str, TravelProfile] = POLICY.profiles
