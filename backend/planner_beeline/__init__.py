"""Предметная область «билайн бизнес»: выездные инженеры связи.

Плагин к ядру планирования (docs/REFACTORING.md). Здесь живёт всё, что
относится к задаче ЛЦТ 2026 №3 и не имеет смысла для других областей:
навыки и транспорт из справочников ТЗ §2.4.1, нормативы длительности,
оборудование бригады, ярусы очерёдности, адаптер выгрузки, генератор
справочника инженеров и сопоставление с контрольным распределением.

Ядро находит плагин по объекту `DOMAIN` (см. `planner.core.registry`).
Состав объекта растёт по мере переноса.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from planner.core.domain import BreakPolicy, Constraint, Consumable, PriorityPolicy
from planner.core.travel import TravelPolicy
from planner_beeline import consumables
from planner_beeline import travel as travel_policy
from planner_beeline.constraints import SkillConstraint, TransportConstraint
from planner_beeline.priority import Lunch, TierPriority


@dataclass(frozen=True)
class BeelineDomain:
    id: str = "beeline"
    title: str = "Билайн Бизнес — выездные инженеры"
    constraints: list[Constraint] = field(
        default_factory=lambda: [SkillConstraint(), TransportConstraint()]
    )
    consumables: list[Consumable] = field(default_factory=consumables.load)
    travel: TravelPolicy = travel_policy.POLICY
    priority: PriorityPolicy = field(default_factory=TierPriority)
    breaks: BreakPolicy | None = field(default_factory=Lunch)


DOMAIN = BeelineDomain()
