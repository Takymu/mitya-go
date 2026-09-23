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
from planner_beeline.priority import TierPriority, lunch
from planner_beeline.spec import SPEC
from planner_beeline.texts import TEXTS, VOCABULARY
from planner_generic.domain import ui as ui_manifest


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
    breaks: BreakPolicy | None = field(default_factory=lunch)
    vocabulary: Vocabulary = VOCABULARY
    ui: dict = field(default_factory=lambda: ui_manifest(SPEC))
    texts: Texts = field(default_factory=lambda: TEXTS)

    # ---------------------------------------------- необязательные возможности
    # Ядро спрашивает их через getattr: есть — пользуется, нет — обходится.
    # Реализации лежат в отдельных модулях и импортируются лениво: им нужны
    # модели плагина, а плагин к этому моменту ещё только загружается.

    def reference(self, scenario: Scenario, plan):
        from planner_beeline import service

        return service.reference(scenario, plan)

    def min_workers(self, scenario: Scenario) -> int:
        from planner_beeline import service

        return service.min_workers(scenario)

    def resize_workers(self, scenario: Scenario, count: int) -> Scenario:
        from planner_beeline import service

        return service.resize_workers(scenario, count)

    def export(self, plan, geo, baseline) -> dict:
        from planner_beeline import service

        return service.export(plan, geo, baseline)

    def import_upload(self, synthetic, name, control=None, control_name=None, seed=42):
        from planner_beeline import service

        return service.import_upload(synthetic, name, control, control_name, seed)

    def register_cli(self, sub) -> None:
        from planner_beeline import cli

        cli.register(sub)

    def describe(self, scenario: Scenario) -> list[str]:
        from planner_beeline import cli

        return cli.describe(scenario)

    def route_lines(self, geo, route) -> list[str]:
        from planner_beeline import report

        return report.timeline_summary(geo, route)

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
