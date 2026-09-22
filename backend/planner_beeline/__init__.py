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
from planner.core.models import Job, Point, Scenario, Worker
from planner_beeline.models import BeelineJob, BeelineWorker, Skill, Transport
from planner.core.texts import Texts, Vocabulary
from planner.core.timeutil import min_to_hhmm
from planner.core.travel import TravelPolicy
from planner_beeline import consumables
from planner_beeline import travel as travel_policy
from planner_beeline.constraints import SkillConstraint, TransportConstraint
from planner_beeline.priority import Lunch, TierPriority
from planner_beeline.texts import TEXTS, VOCABULARY


@dataclass(frozen=True)
class BeelineDomain:
    id: str = "beeline"
    title: str = "Билайн Бизнес — выездные инженеры"
    job_model: type[Job] = BeelineJob
    worker_model: type[Worker] = BeelineWorker
    constraints: list[Constraint] = field(
        default_factory=lambda: [SkillConstraint(), TransportConstraint()]
    )
    consumables: list[Consumable] = field(default_factory=consumables.load)
    travel: TravelPolicy = travel_policy.POLICY
    priority: PriorityPolicy = field(default_factory=TierPriority)
    breaks: BreakPolicy | None = field(default_factory=Lunch)
    vocabulary: Vocabulary = VOCABULARY
    texts: Texts = field(default_factory=lambda: TEXTS)

    def universal_worker(self, scenario: Scenario) -> Worker:
        """Универсал на автомобиле, работающий от самого раннего начала смены
        до самого позднего конца, — ему подходит любая заявка участка."""
        workers = scenario.workers
        available_from = min((w.available_from_min for w in workers), default=540)
        available_to = max((w.available_to_min for w in workers), default=1380)
        return BeelineWorker(
            id="virtual",
            name="дополнительный инженер",
            skills=list(Skill),
            mode=Transport.CAR,
            available_from=min_to_hhmm(available_from),
            available_to=min_to_hhmm(available_to),
            start=Point(
                address=scenario.base.address, lat=scenario.base.lat, lon=scenario.base.lon
            ),
        )


DOMAIN = BeelineDomain()
