"""Совместимость инженера и заявки — обязательные ограничения ТЗ §2.2.

Две проверки из трёх, которые не зависят от времени: «Квалификация»
и «Ресурс». Третья, «Время», — общая для любой предметной области,
её считает валидатор ядра.

Тексты здесь — те же, что видел диспетчер до рефакторинга: они уходят
и в карточку заявки, и в причину неназначения, и в сообщение об ошибке
при ручном переназначении.
"""

from __future__ import annotations

from planner.core.models import Job, Worker
from planner_beeline.models import SKILL_RU, TRANSPORT_RU


class SkillConstraint:
    """Требуемый навык заявки должен входить в навыки инженера."""

    code = "skill"
    title = "Навык"
    missing = "нет навыка"

    def reject(self, worker: Worker, job: Job) -> str | None:
        if job.skill in worker.skills:
            return None
        return f"{worker.name} не владеет навыком «{job.skill.value}»"

    def explain(self, worker: Worker, job: Job) -> str:
        return f"Навык «{SKILL_RU[job.skill]}» — есть (навыки инженера: {worker.skills_ru})"

    def nobody(self, job: Job, workers: list[Worker]) -> str:
        return f"ни у одного инженера нет навыка «{SKILL_RU[job.skill]}»"


class TransportConstraint:
    """Если заявке задан требуемый транспорт, он должен совпасть с транспортом инженера.

    Легенда требования — инженер везёт клиенту оборудование, пешком его
    не доставить (docs/ASSUMPTIONS.md, п.7).
    """

    code = "transport"
    title = "Транспорт"
    missing = "нет нужного транспорта"

    def reject(self, worker: Worker, job: Job) -> str | None:
        if job.required_transport is None or job.required_transport == worker.mode:
            return None
        return (
            f"заявке нужен транспорт «{job.required_transport.value}», "
            f"у {worker.name} — «{worker.mode}»"
        )

    def explain(self, worker: Worker, job: Job) -> str:
        if job.required_transport is None:
            return f"Транспорт — ограничения нет (инженер: {TRANSPORT_RU[worker.mode]})"
        return (
            f"Транспорт — заявке нужен «{TRANSPORT_RU[job.required_transport]}», "
            f"у инженера он и есть"
        )

    def nobody(self, job: Job, workers: list[Worker]) -> str:
        required = TRANSPORT_RU[job.required_transport] if job.required_transport else "—"
        have = ", ".join(sorted({TRANSPORT_RU[w.mode] for w in workers}))
        return (
            f"заявке нужен транспорт «{required}», "
            f"а инженеры с навыком «{SKILL_RU[job.skill]}» передвигаются так: {have}"
        )
