"""Справочник нормативов: тип работ и тип заявки HD дают навык, приоритет и минуты работ и документов."""

from __future__ import annotations

import csv
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

SKILLS = ("local", "connection", "emergency")
PRIORITIES = ("normal", "urgent")


@dataclass(frozen=True)
class Norm:
    """Норматив: минуты технической работы и оформления документов, навык и приоритет."""

    name: str
    tech_min: int
    docs_min: int
    skill: str
    priority: str
    priority_tier: int

    @property
    def total(self) -> int:
        """Минуты работы на объекте по нормативу."""
        return self.tech_min + self.docs_min


@dataclass(frozen=True)
class Rule:
    """Строка справочника: тип работ целиком или *, подстрока типа HD или *, норматив."""

    work_type: str
    hd_match: str
    norm: Norm


def load_rules(path: Path) -> tuple[Rule, ...]:
    """Правила из CSV с разделителем ; и строками-комментариями #; пустой справочник это ValueError."""
    with path.open(encoding="utf-8", newline="") as source:
        rows = [line for line in source if not line.lstrip().startswith("#")]
    rules = tuple(rule_of(row) for row in csv.DictReader(rows, delimiter=";"))
    if not rules:
        raise ValueError(f"пустой справочник нормативов: {path}")
    return rules


def rule_of(row: dict[str, str]) -> Rule:
    """Правило из строки справочника; навык или приоритет вне справочников это ValueError."""
    norm = Norm(
        name=row["normative_name"].strip(),
        tech_min=int(row["tech_min"]),
        docs_min=int(row["docs_min"]),
        skill=row["skill"].strip(),
        priority=row["priority"].strip(),
        priority_tier=int(row["priority_tier"]),
    )
    if norm.skill not in SKILLS or norm.priority not in PRIORITIES:
        raise ValueError(f"норматив {norm.name}: неизвестный навык {norm.skill} или приоритет {norm.priority}")
    return Rule(row["work_type"].strip().casefold(), row["hd_match"].strip().casefold(), norm)


def first_match(rules: Iterable[Rule], work_type: str, hd_type: str) -> Rule | None:
    """Первое сверху правило с совпавшими типом работ (целиком) и типом HD (подстрокой); * подходит любому."""
    work = (work_type or "").strip().casefold()
    hd = (hd_type or "").strip().casefold()
    return next(
        (
            rule
            for rule in rules
            if rule.work_type in ("*", work) and (rule.hd_match == "*" or rule.hd_match in hd)
        ),
        None,
    )


def work_types(rules: Iterable[Rule]) -> list[dict[str, object]]:
    """Типы работ для новой заявки: первое правило каждого типа, без правил на любой тип."""
    seen: dict[str, dict[str, object]] = {}
    for rule in rules:
        title = rule.work_type.capitalize()
        if rule.work_type != "*" and title not in seen:
            seen[title] = {
                "work_type": title,
                "skill": rule.norm.skill,
                "duration_min": rule.norm.total,
                "priority": rule.norm.priority,
                "priority_tier": rule.norm.priority_tier,
                "normative": rule.norm.name,
            }
    return list(seen.values())
