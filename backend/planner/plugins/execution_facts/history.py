"""Синтетическая история отзывов демо, как в первом этапе: детерминированно по человеку, без записей."""

from __future__ import annotations

import hashlib
import random
from datetime import date, timedelta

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


DAYS_BACK = 90
SHIFT = (9 * 60, 19 * 60)
RESULTS = {
    5: ("Работа выполнена, услуга проверена с клиентом", "Подключено, скорость в норме", "Оборудование настроено, клиент доволен"),
    4: ("Работа выполнена, клиент просил приехать раньше", "Подключено, понадобилась перекладка кабеля", "Выполнено, документы оформлены на месте"),
    3: ("Выполнено с задержкой, клиент ждал инженера", "Пришлось вернуться за оборудованием", "Работа выполнена со второго визита"),
}


def past_orders(engineer_id: str, workforce: str, stars: list[int], pool: list[dict], today: date) -> list[dict]:
    """Прошлые заявки к оценкам истории по порядку: тип и адрес из заявок дня, дата за последние 90 дней, время на месте."""
    if not pool:
        return []
    rng = random.Random(_seed(f"orders|{workforce}:{engineer_id}"))
    offsets = sorted((rng.randint(1, DAYS_BACK) for _ in stars), reverse=True)
    base = rng.randrange(10, 80)
    return [
        _past(rng, mark, rng.choice(pool), today - timedelta(days=back), base + offsets[:index].count(back))
        for index, (mark, back) in enumerate(zip(stars, offsets, strict=True))
    ]


def _past(rng: random.Random, stars: int, order: dict, day: date, number: int) -> dict:
    planned = order["planned_min"]
    actual = max(10, round(planned * rng.uniform(0.8, 1.05 if stars == 5 else 1.25 if stars == 4 else 1.6)))
    arrive = rng.randrange(*SHIFT, 5)
    return {
        **order,
        "id": f"И-{day.year}-{day.timetuple().tm_yday:03d}{number:02d}",
        "date": day.isoformat(),
        "actual_min": actual,
        "arrive": f"{arrive // 60:02d}:{arrive % 60:02d}",
        "finish": f"{(arrive + actual) // 60:02d}:{(arrive + actual) % 60:02d}",
        "result": rng.choice(RESULTS[min(max(stars, 3), 5)]),
    }
