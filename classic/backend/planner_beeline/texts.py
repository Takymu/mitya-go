"""Как говорить с диспетчером билайна: заявки, инженеры, смены, оборудование.

Шаблоны фраз — общие, из ядра (`planner.core.texts`). Здесь — существительные
предметной области и две фразы, которые у билайна звучат по-своему:
причина неназначения называет навык, которого не хватило, а про оборудование
говорится как про утренний запас бригады.
"""

from __future__ import annotations

from planner_beeline.models import SKILL_RU
from planner.core.texts import Texts, Vocabulary
from planner_beeline.spec import SPEC
from planner_generic.domain import vocabulary

#: Слова билайна — в domain.yaml.
VOCABULARY: Vocabulary = vocabulary(SPEC)


class BeelineTexts(Texts):
    def qualifier(self, job) -> str:
        """«Все 4 инженера с навыком „Подключение“ заняты» — диспетчеру сразу
        понятно, кого не хватает: людей вообще или людей с конкретным навыком."""
        return f"с навыком «{SKILL_RU[job.skill]}»"

    def no_capacity(self, needs: str) -> str:
        """Оборудование выдаётся бригаде утром на весь день (эксперты, п.4)."""
        return (
            f"для заявки нужно {needs}, "
            "а бригады столько с собой не берут — нужно увеличить утренний запас"
        )

    def baseline_explanation(self) -> str:
        """Базовый вариант задан в ТЗ хакатона — диспетчеру полезно знать откуда."""
        return (
            "Базовый вариант по ТЗ §2.3: заявки в порядке поступления, "
            "каждая — первому подходящему инженеру, без оптимизации маршрута."
        )


TEXTS = BeelineTexts(VOCABULARY)
