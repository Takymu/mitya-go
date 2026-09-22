"""Очерёдность заявок и обеденный перерыв инженеров.

Очерёдность при нехватке ресурсов задали эксперты (п.15): сначала аварии,
потом подключения, потом ремонт и дозаказ. Для солвера это штраф за пропуск
заявки: чем выше класс, тем дороже её не выполнить. Штрафы больше любого
мыслимого пробега и платы за выход инженера, поэтому выполнить заявку всегда
важнее, чем сэкономить километры или людей.

Аварии к тому же выполняются как можно раньше (Q&A, блок 3: «Как можно
раньше нужно выполнить, да. Это авария»).
"""

from __future__ import annotations

from planner.core.domain import PriorityClass
from planner.core.models import Job
from planner_beeline.models import Priority
from planner_beeline.spec import SPEC
from planner_generic.domain import WindowBreak, breaks, priority_classes

#: Классы очерёдности и штрафы за пропуск заданы в domain.yaml.
CLASSES: list[PriorityClass] = priority_classes(SPEC)
EMERGENCY, CONNECTION, REGULAR = (next(c for c in CLASSES if c.code == code)
                                  for code in ("emergency", "connection", "regular"))


class TierPriority:
    """Класс заявки по ярусу из справочника нормативов.

    Ярус определяется типом работ, а не навыком: дозаказ делает тот же
    инженер, что и подключение, но при дефиците он уступает подключению.
    Заявка, помеченная срочной, — всегда авария, даже если ярус у неё не
    проставлен: так приходят срочные заявки, введённые диспетчером вручную.
    """

    classes = CLASSES

    def of(self, job: Job) -> PriorityClass:
        if job.priority is Priority.URGENT or job.priority_tier == 1:
            return EMERGENCY
        if job.priority_tier == 2:
            return CONNECTION
        return REGULAR


def lunch() -> WindowBreak | None:
    """Обед из domain.yaml: 45 минут в окне 13:00–15:00 (Q&A, блок 5)."""
    return breaks(SPEC)
