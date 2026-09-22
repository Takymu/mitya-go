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

from planner.core.domain import Break, PriorityClass
from planner.core.models import Job, Worker
from planner_beeline.models import Priority

EMERGENCY = PriorityClass("emergency", "авария", drop_penalty=10_000_000, asap=True)
CONNECTION = PriorityClass("connection", "подключение", drop_penalty=2_000_000)
REGULAR = PriorityClass("regular", "ремонт и дозаказ", drop_penalty=1_000_000)


class TierPriority:
    """Класс заявки по ярусу из справочника нормативов.

    Ярус определяется типом работ, а не навыком: дозаказ делает тот же
    инженер, что и подключение, но при дефиците он уступает подключению.
    Заявка, помеченная срочной, — всегда авария, даже если ярус у неё не
    проставлен: так приходят срочные заявки, введённые диспетчером вручную.
    """

    classes = [EMERGENCY, CONNECTION, REGULAR]

    def of(self, job: Job) -> PriorityClass:
        if job.priority is Priority.URGENT or job.priority_tier == 1:
            return EMERGENCY
        if job.priority_tier == 2:
            return CONNECTION
        return REGULAR


class Lunch:
    """Обед 45 минут в окне 13:00–15:00 (Q&A, блок 5: «абсолютно не обязательно»,
    но «будет интересно»). Включается параметром плана; тем, чья смена не
    накрывает окно обеда целиком, перерыв не положен."""

    WINDOW = (13 * 60, 15 * 60)
    DURATION_MIN = 45

    def breaks(self, worker: Worker) -> list[Break]:
        start, end = self.WINDOW
        if worker.available_from_min > start or worker.available_to_min < end:
            return []
        return [Break(start, end, self.DURATION_MIN)]
