"""Справочник оборудования: правила потребности заявки по типу работ, утренний запас бригады и названия видов."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

import yaml

from planner.kernel.records import Order


@dataclass(frozen=True)
class Rule:
    """Правило потребности: тип работ целиком, подстрока типа HD, что взять; * подходит любому."""

    work_type: str
    hd_match: str
    items: Mapping[str, int]


@dataclass(frozen=True)
class Equipment:
    """Правила по порядку, утренний запас бригады по видам и названия видов из данных."""

    rules: tuple[Rule, ...]
    stock: Mapping[str, int]
    titles: Mapping[str, str]

    def needs(self, order: Order | None) -> dict[str, int]:
        """Потребность заявки из её данных, если уже посчитана, иначе по первому подходящему правилу."""
        fields = order.fields if order else {}
        stored = fields.get("equipment")
        if isinstance(stored, Mapping):
            given = {str(kind): int(amount) for kind, amount in stored.items()}
        else:
            rule = first_match(self.rules, fields.get("work_type") or "", fields.get("hd_type") or "")
            given = dict(rule.items) if rule else {}
        return {kind: amount for kind, amount in given.items() if amount > 0}

    def title(self, kind: str) -> str:
        """Название вида оборудования; без названия сам вид."""
        return self.titles.get(kind, kind)


def load_equipment(path: Path) -> Equipment:
    """Справочник из YAML с разделами needs, stock и titles."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    rules = tuple(
        Rule(
            work_type=str(item.get("work_type", "*")).strip().casefold(),
            hd_match=str(item.get("hd_match", "*")).strip().casefold(),
            items={str(kind): int(amount) for kind, amount in (item.get("items") or {}).items()},
        )
        for item in raw.get("needs") or []
    )
    return Equipment(
        rules=rules,
        stock={str(kind): int(amount) for kind, amount in (raw.get("stock") or {}).items()},
        titles={str(kind): str(title) for kind, title in (raw.get("titles") or {}).items()},
    )


def first_match(rules: Iterable[Rule], work_type: str, hd_type: str) -> Rule | None:
    """Первое сверху правило с совпавшим типом работ (целиком) и типом HD (подстрокой)."""
    work = work_type.strip().casefold()
    hd = hd_type.strip().casefold()
    for rule in rules:
        if rule.work_type not in ("*", work):
            continue
        if rule.hd_match != "*" and rule.hd_match not in hd:
            continue
        return rule
    return None
