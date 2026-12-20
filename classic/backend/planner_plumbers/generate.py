"""Демонстрационный день сантехников: 40 вызовов и 6 сантехников.

    python -m planner_plumbers.generate [--seed 42] [--jobs 40]

Точки случайные в пределах новосибирского Академгородка; адреса к ним
подобраны для наглядности и с координатами не сверялись. Сценарий нужен,
чтобы показать вторую предметную область, а не чтобы по нему ездить.
"""

from __future__ import annotations

import argparse
import random

from planner.core.models import Point, Scenario, ScenarioMeta
from planner.core.timeutil import min_to_hhmm
from planner.infra import scenario_store
from planner_generic import GenericJob, GenericWorker

BASE = Point(address="Новосибирск, ул. Ильича, 6 (диспетчерская)", lat=54.8430, lon=83.0930)

#: Район → примерный центр; точка относится к ближайшему.
DISTRICTS = {
    "Верхняя зона": (54.843, 83.093),
    "Нижняя зона": (54.857, 83.110),
    "Щ": (54.832, 83.112),
    "Шлюз": (54.860, 83.068),
}
BOX = ((54.815, 54.870), (83.055, 83.140))

STREETS = [
    "Морской проспект", "ул. Ильича", "ул. Пирогова", "ул. Золотодолинская",
    "ул. Терешковой", "ул. Жемчужная", "ул. Демакова", "ул. Вахтангова",
    "ул. Строителей", "ул. Иванова", "ул. Российская", "ул. Правды",
    "ул. Николаева", "ул. Арбузова", "ул. Шатурская", "ул. Экваторная",
]

#: Допуск → доля вызовов и разброс длительности работ, мин.
KINDS = {
    "water": (0.6, (30, 60)),
    "heating": (0.3, (45, 90)),
    "gas": (0.1, (60, 90)),
}
SLOTS = [("09:00", "11:00"), ("11:00", "13:00"), ("13:00", "15:00"), ("15:00", "17:00"), ("17:00", "19:00")]

#: Сантехники: допуски, передвижение, смена; у пешего — свой дом вместо диспетчерской.
WORKERS = [
    (["water", "heating"], "van", "08:00", "17:00"),
    (["water"], "van", "09:00", "18:00"),
    (["water", "heating", "gas"], "van", "09:00", "18:00"),
    (["heating", "gas"], "van", "08:00", "17:00"),
    (["water"], "foot", "09:00", "18:00"),
    (["water", "heating"], "van", "12:00", "21:00"),
]


def district(lat: float, lon: float) -> str:
    return min(DISTRICTS, key=lambda d: (DISTRICTS[d][0] - lat) ** 2 + (DISTRICTS[d][1] - lon) ** 2)


def point(rng: random.Random) -> tuple[float, float]:
    (lat0, lat1), (lon0, lon1) = BOX
    return round(rng.uniform(lat0, lat1), 6), round(rng.uniform(lon0, lon1), 6)


def job(rng: random.Random, number: int, emergency: bool) -> GenericJob:
    kind = rng.choices(list(KINDS), weights=[w for w, _ in KINDS.values()])[0]
    low, high = KINDS[kind][1]
    lat, lon = point(rng)
    if emergency:
        start = rng.randrange(8 * 60, 16 * 60, 15)
        window = (min_to_hhmm(start), "22:00")
        service = rng.randrange(60, 121, 10)
    else:
        window = rng.choice(SLOTS)
        service = rng.randrange(low, high + 1, 5)
    return GenericJob(
        id=f"C-{number:03d}",
        address=f"Новосибирск, {rng.choice(STREETS)}, {rng.randint(1, 40)}, кв. {rng.randint(1, 120)}",
        district=district(lat, lon),
        lat=lat,
        lon=lon,
        service_min=service,
        window_start=window[0],
        window_end=window[1],
        capability=kind,
        priority_class="emergency" if emergency else "regular",
        needs={"mixer": 1} if kind == "water" and not emergency and rng.random() < 0.3 else {},
    )


def worker(rng: random.Random, number: int, spec: tuple) -> GenericWorker:
    capabilities, mode, start, end = spec
    home = BASE
    if mode == "foot":
        lat, lon = DISTRICTS["Верхняя зона"]
        home = Point(address="Новосибирск, Морской проспект (живёт рядом)", lat=lat + 0.002, lon=lon - 0.004)
    return GenericWorker(
        id=f"P{number}",
        name=f"Сантехник {number}",
        mode=mode,
        available_from=start,
        available_to=end,
        start=home,
        capabilities=capabilities,
        stock={"mixer": 3} if "gas" in capabilities and "water" in capabilities else {},
    )


def generate(seed: int = 42, jobs: int = 40, emergencies: int = 6) -> Scenario:
    rng = random.Random(seed)
    flags = [True] * emergencies + [False] * (jobs - emergencies)
    rng.shuffle(flags)
    return Scenario(
        id="plumbers-demo",
        domain="plumbers",
        name="Сантехники: демонстрационный день",
        date="2026-09-24",
        base=BASE,
        jobs=[job(rng, n, flag) for n, flag in enumerate(flags, start=1)],
        workers=[worker(rng, n, spec) for n, spec in enumerate(WORKERS, start=1)],
        meta=ScenarioMeta(
            source="planner_plumbers.generate",
            generator_seed=seed,
            notes="точки случайные, адреса для наглядности и с координатами не сверялись",
        ),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--jobs", type=int, default=40)
    args = parser.parse_args()
    path = scenario_store.save(generate(args.seed, args.jobs))
    print(f"сохранено: {path}")


if __name__ == "__main__":
    main()
