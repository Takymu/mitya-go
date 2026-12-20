"""Заявка и инженер билайна: поля из справочников ТЗ §2.4.1.

Ядро знает про задание только то, что нужно любому выездному планированию:
адрес, окно, длительность. Исполнителя — стартовую точку, доступность
и режим передвижения. Всё остальное — навык, требуемый транспорт, тип
работ из выгрузки, приоритет и ярус очерёдности — поля билайна, и они
живут здесь, в наследниках моделей ядра.

Ядро хранит такие объекты как есть и отдаёт их обратно плагину в хуки,
поэтому типизация внутри плагина сохраняется полностью.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import Field

from planner.core.models import Job, Worker


class Skill(StrEnum):
    """Справочник навыков (ТЗ §2.4.1). Заявка требует ровно один, инженер имеет 1–3."""

    LOCAL = "local"
    CONNECTION = "connection"
    EMERGENCY = "emergency"


class Transport(StrEnum):
    """Справочник типов транспорта (ТЗ §2.4.1). У инженера ровно один."""

    CAR = "car"
    FOOT = "foot"
    BIKE = "bike"
    PUBLIC = "public"


class Priority(StrEnum):
    """Приоритет заявки (ТЗ §2.4.1)."""

    NORMAL = "normal"
    URGENT = "urgent"


SKILL_RU: dict[Skill, str] = {
    Skill.LOCAL: "Локальные работы",
    Skill.CONNECTION: "Подключение и дозаказы",
    Skill.EMERGENCY: "Аварийные работы",
}

TRANSPORT_RU: dict[Transport, str] = {
    Transport.CAR: "автомобиль",
    Transport.FOOT: "пешком",
    Transport.BIKE: "велосипед",
    Transport.PUBLIC: "общественный транспорт",
}

PRIORITY_RU: dict[Priority, str] = {
    Priority.NORMAL: "обычная",
    Priority.URGENT: "срочная",
}


class BeelineJob(Job):
    """Заявка на выезд (ТЗ §2.4 «Минимальные поля»)."""

    skill: Skill
    work_type: str = ""  # «Тип заявки BK» как в выгрузке
    description: str = ""  # «Тип заявки HD» как в выгрузке
    priority: Priority = Priority.NORMAL
    #: Очерёдность при нехватке ресурсов (ответ экспертов, п.15):
    #: 1 — авария, 2 — подключение, 3 — ремонт и дозаказ.
    priority_tier: int = 3
    required_transport: Transport | None = None


class BeelineWorker(Worker):
    """Инженер. В терминах заказчика — «бригада», но это один человек (Q&A, блок 1)."""

    skills: list[Skill] = Field(min_length=1, max_length=3)

    @property
    def skills_ru(self) -> str:
        return ", ".join(SKILL_RU[s].lower() for s in self.skills)
