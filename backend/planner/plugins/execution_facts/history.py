"""Синтетическая история отзывов демо, как в первом этапе: детерминированно по человеку, без записей."""

from __future__ import annotations

import hashlib
import random

RESERVE = "R-"
TIERS = "XGL"
FIXED = {"X": (5,) * 54 + (4,) * 6, "G": (5,) * 20 + (4,) * 40, "L": (3,) * 40 + (4,) * 20}
CHOICES = ((5,) * 9 + (4,), (5, 4, 4), (3, 3, 4))
SEED = 42


def synthetic(engineer_id: str, workforce: str) -> list[int]:
    """Оценки истории: у резерва (id `R-...`) постоянный набор по классу X, G, L в id, у остальных случайный по человеку."""
    if not workforce or workforce == "toy":
        return []
    tier = next((tier for tier in TIERS if f"-{tier}" in engineer_id), None)
    if engineer_id.startswith(RESERVE) and tier:
        return list(FIXED[tier])
    rng = random.Random(_seed(f"reviews|{workforce}:{engineer_id}"))
    group = TIERS.index(tier) if tier else rng.randrange(5)
    if group == 4:
        return []
    return [rng.choice(CHOICES[min(group, 2)]) for _ in range(rng.randint(45, 90))]


def _seed(value: str) -> int:
    return int.from_bytes(hashlib.sha256(f"{SEED}|{value}".encode()).digest()[:8], "big")
