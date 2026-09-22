"""Оборудование бригады как расходуемый ресурс (ответ экспертов, п.4).

«Бригада получает оборудование в офисе сразу на весь рабочий день» — то есть
роутеры и приставки берутся утром и тратятся по маршруту без пополнения.
Для ядра это обычная вместимость: у каждого вида оборудования свой запас,
и сумма потребностей по маршруту не может его превысить.

Какое оборудование нужно заявке и сколько его берут с собой, задаётся
в data/beeline/config/equipment.yaml; разбор этого файла — `planner_beeline.equipment`.
"""

from __future__ import annotations

from dataclasses import dataclass

from planner.core.models import Job, Worker
from planner_beeline import equipment as equipment_module


@dataclass(eq=False)
class EquipmentItem:
    """Один вид оборудования: роутер, ТВ-приставка."""

    kind: str
    title: str
    config: equipment_module.EquipmentConfig

    def demand(self, job: Job) -> int:
        return equipment_module.job_needs(job, self.config).get(self.kind, 0)

    def capacity(self, worker: Worker) -> int:
        return equipment_module.stock_for(worker.id, self.config).get(self.kind, 0)


def load() -> list[EquipmentItem]:
    """Все виды оборудования из конфигурации — в порядке, стабильном между запусками."""
    config = equipment_module.load()
    return [EquipmentItem(kind, config.title(kind), config) for kind in config.kinds]
