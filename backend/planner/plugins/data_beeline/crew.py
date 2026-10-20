"""Синтетический состав бригад по справочнику config/engineers.yaml, перенос ingest/engineers.py с тем же seed."""

from __future__ import annotations

import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import yaml

from planner.kernel.messages import message
from planner.kernel.records import Engineer, Order
from planner.kernel.vocabulary import MAX_ENGINEERS

PLUGIN = "data-beeline"
SKILLS = ("local", "connection", "emergency")
MODES = ("car", "foot", "bike", "public")
SKILL_SIZES = {"one": 1, "two": 2, "three": 3}
MAX_ATTEMPTS = 100
MIN_ENGINEERS = 6


@dataclass(frozen=True)
class Shift:
    """Смена в минутах дня и её доля в составе."""

    start: int
    end: int
    share: float


@dataclass(frozen=True)
class RemoteBase:
    """Выездная база: сколько автомобилистов начинают день в центре заявок этих районов."""

    districts: tuple[str, ...]
    engineers: int


@dataclass(frozen=True)
class CrewConfig:
    """Параметры состава участка из справочника."""

    count: int
    skills_mix: Mapping[str, float]
    skill_demand_floor: float
    transport_mix: Mapping[str, float]
    shifts: tuple[Shift, ...]
    required_transport_share: float
    min_cars: int
    remote_bases: tuple[RemoteBase, ...] = ()


def load_config(path: Path, region: str) -> CrewConfig:
    """Умолчания справочника, поверх них раздел участка; без count это ошибка справочника."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    merged: dict[str, Any] = {**(raw.get("defaults") or {}), **((raw.get("regions") or {}).get(region) or {})}
    if "count" not in merged:
        raise ValueError(f"в {path} не задан count для участка {region!r}")
    return CrewConfig(
        count=int(merged["count"]),
        skills_mix=dict(merged["skills_mix"]),
        skill_demand_floor=float(merged["skill_demand_floor"]),
        transport_mix=dict(merged["transport_mix"]),
        shifts=tuple(
            Shift(clock(item["start"]), clock(item["end"]), float(item["share"])) for item in merged["shifts"]
        ),
        required_transport_share=float(merged["required_transport_share"]),
        min_cars=int(merged["min_cars"]),
        remote_bases=tuple(
            RemoteBase(tuple(base["districts"]), int(base["engineers"])) for base in merged.get("remote_bases", [])
        ),
    )


def generate(
    config: CrewConfig, seed: int, orders: Sequence[Order], work: Mapping[str, int], office: Mapping[str, Any]
) -> tuple[tuple[Engineer, ...], int]:
    """Состав и seed, на котором сошлись инварианты; work это минуты работы заявок для спроса на навыки."""
    for attempt in range(MAX_ATTEMPTS):
        engineers = generate_once(seed + attempt, config, orders, work, office)
        if valid(engineers, config):
            return engineers, seed + attempt
    raise ValueError(message(PLUGIN, "crew.failed", attempts=MAX_ATTEMPTS))


def generate_once(
    seed: int, config: CrewConfig, orders: Sequence[Order], work: Mapping[str, int], office: Mapping[str, Any]
) -> tuple[Engineer, ...]:
    """Один состав: смены по долям, транспорт и число навыков по квотам, навыки по спросу, выездные базы."""
    rng = random.Random(seed)
    demand = skill_demand(orders, work, config.skill_demand_floor)
    shifts = shift_plan(config)
    transports = quota(config.transport_mix, config.count)
    sizes = [SKILL_SIZES[size] for size in quota(config.skills_mix, config.count)]
    rng.shuffle(transports)
    rng.shuffle(sizes)
    engineers = tuple(
        Engineer(
            id=f"E{index + 1:02d}",
            name=f"Инженер {index + 1:02d}",
            mode=transports[index],
            fields={
                "skills": pick_skills(rng, demand, sizes[index]),
                "shift_start": shifts[index].start,
                "shift_end": shifts[index].end,
                "start": dict(office),
            },
        )
        for index in range(config.count)
    )
    return with_remote_bases(engineers, config, orders)


def skill_demand(orders: Sequence[Order], work: Mapping[str, int], floor: float) -> dict[str, float]:
    """Доля навыка в спросе по рабочим минутам, не ниже floor, нормированная к единице."""
    minutes = {skill: 0.0 for skill in SKILLS}
    for order in orders:
        minutes[order.fields["skill"]] += work[order.id]
    total = sum(minutes.values()) or 1.0
    shares = {skill: max(value / total, floor) for skill, value in minutes.items()}
    norm = sum(shares.values())
    return {skill: value / norm for skill, value in shares.items()}


def pick_skills(rng: random.Random, demand: Mapping[str, float], how_many: int) -> list[str]:
    """how_many разных навыков с весом спроса, в порядке справочника навыков."""
    remaining = dict(demand)
    chosen: list[str] = []
    for _ in range(how_many):
        if not remaining:
            break
        keys = sorted(remaining)
        skill = rng.choices(keys, weights=[remaining[key] for key in keys], k=1)[0]
        chosen.append(skill)
        remaining.pop(skill)
    return sorted(chosen, key=SKILLS.index)


def quota(weights: Mapping[str, float], total: int) -> list[str]:
    """total мест по долям методом наибольших остатков."""
    keys = sorted(weights)
    norm = sum(weights[key] for key in keys) or 1.0
    exact = {key: weights[key] / norm * total for key in keys}
    counts = {key: int(exact[key]) for key in keys}
    result = [key for key in keys for _ in range(counts[key])]
    remainder = sorted(keys, key=lambda key: (-(exact[key] - counts[key]), key))
    result += [remainder[index % len(remainder)] for index in range(max(0, total - len(result)))]
    return result[:total]


def shift_plan(config: CrewConfig) -> list[Shift]:
    """Смены по долям без случайности; не хватает мест: первая смена."""
    plan = [shift for shift in config.shifts for _ in range(round(shift.share * config.count))]
    plan += [config.shifts[0]] * max(0, config.count - len(plan))
    return plan[: config.count]


def valid(engineers: Sequence[Engineer], config: CrewConfig) -> bool:
    """Инварианты состава, как check_invariants в ingest/engineers.py."""
    shifts = {shift_of(engineer) for engineer in engineers}
    cars = [engineer for engineer in engineers if engineer.mode == "car"]
    return (
        all(sum(skill in engineer.fields["skills"] for engineer in engineers) >= 2 for skill in SKILLS)
        and all(any("emergency" in e.fields["skills"] for e in engineers if shift_of(e) == shift) for shift in shifts)
        and {engineer.mode for engineer in engineers} >= set(MODES)
        and len(cars) >= config.min_cars
        and all(any("connection" in e.fields["skills"] for e in cars if shift_of(e) == shift) for shift in shifts)
        and any(len(engineer.fields["skills"]) == 1 for engineer in engineers)
    )


def shift_of(engineer: Engineer) -> tuple[int, int]:
    """Смена инженера."""
    return engineer.fields["shift_start"], engineer.fields["shift_end"]


def with_remote_bases(
    engineers: tuple[Engineer, ...], config: CrewConfig, orders: Sequence[Order]
) -> tuple[Engineer, ...]:
    """Первые свободные автомобилисты начинают день в центре заявок районов выездной базы."""
    drivers = [engineer.id for engineer in engineers if engineer.mode == "car"]
    moved: dict[str, tuple[dict[str, Any], str]] = {}
    for base in config.remote_bases:
        point = centroid(orders, base.districts)
        if point is None:
            continue
        for engineer_id in drivers[: base.engineers]:
            moved[engineer_id] = (point, base.districts[0])
        drivers = drivers[base.engineers :]
    return tuple(
        replace(
            engineer,
            name=f"{engineer.name} ({moved[engineer.id][1]})",
            fields={**engineer.fields, "start": moved[engineer.id][0]},
        )
        if engineer.id in moved
        else engineer
        for engineer in engineers
    )


def centroid(orders: Sequence[Order], districts: Sequence[str]) -> dict[str, Any] | None:
    """Центр тяжести заявок с координатами в этих районах."""
    wanted = {name.strip().casefold() for name in districts}
    points = [
        order.point
        for order in orders
        if order.point and str(order.fields.get("district") or "").strip().casefold() in wanted
    ]
    if not points:
        return None
    return {
        "lat": sum(point.lat for point in points) / len(points),
        "lon": sum(point.lon for point in points) / len(points),
        "address": f"выездная база: {', '.join(districts)}",
    }


def with_required_cars(orders: Sequence[Order], seed: int, share: float) -> tuple[Order, ...]:
    """Часть заявок на подключение получает требование ехать на машине, выбор по seed состава."""
    candidates = [order.id for order in orders if order.fields.get("skill") == "connection"]
    how_many = int(round(len(candidates) * share))
    chosen = set(random.Random(seed).sample(candidates, how_many)) if how_many > 0 else set()
    return tuple(
        replace(order, fields={**order.fields, "required_mode": "car"}) if order.id in chosen else order
        for order in orders
    )


def min_count(config: CrewConfig) -> int:
    """Наименьший состав участка, при котором квоты транспорта сходятся."""
    for count in range(MIN_ENGINEERS, MAX_ENGINEERS):
        modes = quota(config.transport_mix, count)
        if modes.count("car") >= config.min_cars and set(MODES) <= set(modes):
            return count
    raise ValueError("квоты транспорта не сходятся ни при каком составе")


def clock(hhmm: str) -> int:
    """Минута дня из HH:MM справочника."""
    hours, mins = str(hhmm).split(":")
    return int(hours) * 60 + int(mins)
