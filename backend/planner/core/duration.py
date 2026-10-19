"""Единый расчёт работы на объекте без времени переезда."""

from __future__ import annotations

import hashlib
import math
import random
import re

from planner.core.models import ObjectFactors, Order, Skill
from planner.core.stage2_config import settings


def stable_seed(value: str, seed: int = 42) -> int:
    return int.from_bytes(hashlib.sha256(f"{seed}|{value}".encode()).digest()[:8], "big")


def synthetic_factors(order: Order, seed: int = 42) -> ObjectFactors:
    house = re.sub(r"\s+", " ", order.address_normalized or order.address).strip().casefold()
    building = random.Random(stable_seed(house, seed))
    task = random.Random(stable_seed(f"{house}|{order.id}", seed))
    floors = building.choice([5, 9, 12, 16, 20])
    entrances = building.randint(1, 6)
    gigabit = order.attributes.get("gigabit")
    return ObjectFactors(
        floor=task.randint(1, floors), elevator=floors >= 9 or building.random() > 0.70,
        entrances=entrances, apartments=floors * entrances * building.choice([3, 4, 6]),
        wiring=task.choices(["ready", "normal", "complex"], [0.25, 0.50, 0.25])[0],
        gigabit=gigabit if isinstance(gigabit, bool) else None,
        building_type="apartment", source="synthetic",
        sources={"building": "Синтетическая модель дома, устойчивый seed", "gigabit": "Рабочий набор" if isinstance(gigabit, bool) else "Нет данных"},
    )


def with_duration(order: Order, enabled: bool = True, *, synthesize: bool = False, seed: int = 42) -> Order:
    result = order.model_copy(deep=True)
    if result.base_duration_min is None:
        result.base_duration_min = result.duration_min
    if result.base_tech_min is None and result.work_type:
        from planner.ingest.normatives import classify
        norm = classify(result.work_type, result.description)
        if norm.duration_min == result.base_duration_min:
            result.base_tech_min = norm.tech_min
            result.base_docs_min = norm.docs_min
    if result.object_factors is None and synthesize and result.base_tech_min is not None:
        result.object_factors = synthetic_factors(result, seed)
    factors = result.object_factors
    tech = result.base_tech_min
    if tech is None:
        result.duration_min = result.base_duration_min
        result.complexity_factor = 1.0
        result.duration_explanation = ["Исходная длительность сохранена: технический норматив не выделен."]
        return result
    reasons = []
    factor = 1.0
    config = settings()["duration"]
    if enabled and factors:
        if factors.elevator is False and factors.floor and factors.floor >= 5:
            delta = config["no_lift_high"] if factors.floor >= 10 else config["no_lift_medium"]
            factor += delta
            reasons.append(f"Этаж {factors.floor}, без лифта: +{delta:.0%}")
        if result.skill is Skill.CONNECTION and factors.wiring != "normal":
            delta = config[f"wiring_{factors.wiring}"]
            factor += delta
            reasons.append(f"Проводка {'подготовлена' if factors.wiring == 'ready' else 'требует сложной прокладки'}: {delta:+.0%}")
        if result.skill is Skill.EMERGENCY:
            delta = min(0.25, 0.03 * max(0, (factors.entrances or 1) - 1) + 0.001 * max(0, (factors.apartments or 40) - 40))
            factor += delta
            if delta:
                reasons.append(f"Масштаб общей сети дома: +{delta:.0%}")
        if result.skill is Skill.CONNECTION and factors.gigabit is True:
            factor += config["gigabit"]
            reasons.append(f"Гигабитное подключение: +{config['gigabit']:.0%}")
    factor = round(max(config["minimum_factor"], min(config["maximum_factor"], factor)), 4)
    result.complexity_factor = factor
    result.duration_min = math.ceil(round(tech * factor, 8) + result.base_docs_min)
    result.duration_explanation = [f"{tech} мин работ × {factor:g} + {result.base_docs_min} мин документов = {result.duration_min} мин", *reasons]
    if factors and factors.source == "synthetic":
        result.duration_explanation.append("Характеристики дома синтетические; время дороги считается отдельно.")
    return result
