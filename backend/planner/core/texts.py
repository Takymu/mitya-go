"""Тексты для пользователя: словарь предметной области и шаблоны фраз.

ТЗ требует объяснять результат «понятным пользователю языком». Понятный язык
у каждой предметной области свой: у билайна «заявка» и «инженер», у
сантехников — «вызов» и «мастер», у плиточников — «объект» и «бригада».
Ядро собирает фразы по шаблонам, а существительные берёт из словаря
предметной области (`Vocabulary`).

Язык один — русский (docs/REFACTORING.md §10). Поэтому словарь хранит
существительное во всех падежах, которые встречаются в шаблонах, и род —
чтобы согласовать «назначена/назначен» и «занят/занята».

Если шаблон ядра предметной области не подходит, она подменяет его:
наследует `Texts`, переопределяет нужный метод и отдаёт экземпляр
в `DomainPlugin.texts`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

Gender = Literal["m", "f", "n"]


def plural(count: int, one: str, few: str, many: str) -> str:
    """Форма слова после числа: 1 заявка, 2 заявки, 5 заявок."""
    if count % 10 == 1 and count % 100 != 11:
        return one
    if 2 <= count % 10 <= 4 and not 12 <= count % 100 <= 14:
        return few
    return many


@dataclass(frozen=True)
class Noun:
    """Существительное в тех формах, которые встречаются в шаблонах ядра."""

    nom: str  #: именительный: заявка
    gen: str  #: родительный: заявки
    dat: str  #: дательный: заявке
    acc: str  #: винительный: заявку
    nom_pl: str  #: именительный множественного: заявки
    gen_pl: str  #: родительный множественного: заявок
    dat_pl: str  #: дательный множественного: заявкам
    gender: Gender

    def counted(self, count: int) -> str:
        """Форма после числа: 1 заявка, 2 заявки, 5 заявок."""
        return plural(count, self.nom, self.gen, self.gen_pl)

    def agree(self, masculine: str, feminine: str, neuter: str) -> str:
        """Слово, согласованное с этим существительным по роду."""
        return {"m": masculine, "f": feminine, "n": neuter}[self.gender]


@dataclass(frozen=True)
class Vocabulary:
    """Как предметная область называет то, с чем работает ядро."""

    #: Задание: «заявка», «вызов».
    job: Noun

    #: Исполнитель: «инженер», «мастер».
    worker: Noun

    #: Время, когда исполнитель работает: «смена».
    shift: Noun

    #: Расходуемые ресурсы вместе: «оборудование», «материалы».
    resources: Noun

    #: Откуда исполнители выезжают по умолчанию: «офис», «склад».
    base: str = "база"

    #: Почему исполнитель может не подойти заданию в принципе, — чтобы сказать
    #: «не подходят по навыку или транспорту».
    compatibility: str = "по требованиям"

    #: Каким должен быть подходящий исполнитель: «с нужным навыком и транспортом».
    capable: str = "с подходящими допусками"


@dataclass
class Texts:
    """Шаблоны фраз ядра. Предметная область может переопределить любой."""

    vocabulary: Vocabulary
    _metric_titles: dict[str, str] = field(default_factory=dict, init=False, repr=False)

    # ------------------------------------------------------------ удобства

    @property
    def job(self) -> Noun:
        return self.vocabulary.job

    @property
    def worker(self) -> Noun:
        return self.vocabulary.worker

    @property
    def shift(self) -> Noun:
        return self.vocabulary.shift

    @property
    def resources(self) -> Noun:
        return self.vocabulary.resources

    def qualifier(self, job) -> str:
        """Кто вообще мог бы взять задание: «с навыком „Подключение“».

        Подставляется после слова «исполнитель» в причинах неназначения:
        «все 4 инженера с навыком „Подключение“ заняты». По умолчанию пусто.
        """
        return ""

    def _who(self, job) -> str:
        qualifier = self.qualifier(job)
        return f" {qualifier}" if qualifier else ""

    # ------------------------------------------------------- нарушения плана

    def shortage(self, title: str, nth: int, stock: int) -> str:
        return (
            f"не хватает {self.resources.gen}: «{title}» нужен {nth}-й раз, "
            f"а утром взято {stock}"
        )

    def over_shift(self, finish: str, available_to: str, over_min: int) -> str:
        return f"окончание {finish} выходит за {self.shift.acc} {available_to} (на {over_min} мин)"

    def no_worker(self, worker_id: str) -> str:
        return f"в сценарии нет {self.worker.gen} {worker_id}"

    def no_job(self, job_id: str) -> str:
        return f"в сценарии нет {self.job.gen} {job_id}"

    def duplicate(self, job_id: str, first: str, second: str) -> str:
        assigned = self.job.agree("назначен", "назначена", "назначено")
        return f"{self.job.nom} {job_id} {assigned} дважды: {first} и {second}"

    def shifted_neighbour(self, job_id: str, text: str) -> str:
        return f"вставка сдвинула бы {self.job.acc} {job_id}: {text}"

    # --------------------------------------------------- причины неназначения

    def no_coords(self) -> str:
        return f"не удалось определить координаты адреса — {self.job.acc} нужно уточнить вручную"

    def no_capacity(self, needs: str) -> str:
        return (
            f"для {self.job.gen} нужно {needs}, а {self.worker.nom_pl} столько "
            "с собой не берут — нужно увеличить запас"
        )

    def unreachable(self, job, mode_title: str, km: float, minutes: int) -> str:
        fastest = self.worker.agree("самый быстрый", "самая быстрая", "самое быстрое")
        return (
            f"до адреса {km:.0f} км: даже {fastest} {self.worker.nom}{self._who(job)} "
            f"({mode_title}) доедет за {minutes} мин "
            f"и не успеет к концу окна {job.window_end}"
        )

    def outside_shifts(self, job, shifts: list[str]) -> str:
        return (
            f"окно {job.window_start}–{job.window_end} и {job.service_min} мин работы "
            f"не помещаются в {self.shift.nom_pl} {self.worker.gen_pl}{self._who(job)} "
            f"({', '.join(shifts)})"
        )

    def all_busy(self, job, count: int) -> str:
        window = f"в окно {job.window_start}–{job.window_end}"
        if count == 1:
            only = self.worker.agree("единственный", "единственная", "единственное")
            busy = self.worker.agree("занят", "занята", "занято")
            return f"{only} {self.worker.nom}{self._who(job)} {busy} {window}"
        return f"все {count} {self.worker.counted(count)}{self._who(job)} заняты {window}"

    def manual_removed(self) -> str:
        removed = self.job.agree("снят", "снята", "снято")
        return f"{removed} с маршрута вручную диспетчером"

    def reason_title(self, code: str) -> str:
        """Коротко — для сводки по плану и значка в списке неназначенных."""
        removed = self.job.agree("снят", "снята", "снято")
        return {
            "NO_SLOT": "не хватило мощности",
            "AVAILABILITY": f"окно не попадает в {self.shift.nom_pl}",
            "UNREACHABLE": "слишком далеко",
            "NO_COORDS": "нет координат",
            "NO_CAPACITY": f"не хватает {self.resources.gen}",
            "MANUAL": f"{removed} вручную",
        }.get(code, code)

    # ------------------------------------------------------ карточка задания

    def shift_check(self, available_from: str, available_to: str, route_end: str) -> str:
        return (
            f"{self.shift.nom.capitalize()} {available_from}–{available_to}: "
            f"маршрут завершается в {route_end}"
        )

    def resources_check(self, needs: str, spent: str) -> str:
        return f"{self.resources.nom.capitalize()}: нужен {needs}; израсходовано {spent}"

    def no_resources_needed(self) -> str:
        return f"{self.resources.nom.capitalize()} — не требуется"

    def alternative_cheaper(self, name: str, km: float) -> str:
        whose = self.worker.agree("его", "её", "его")
        return f"{name} — +{km:.1f} км к {whose} маршруту"

    def alternatives_incompatible(self, count: int) -> str:
        return (
            f"ещё {count} {self.worker.counted(count)} — не подходят "
            f"{self.vocabulary.compatibility}"
        )

    def why_cheapest(self, km: float) -> str:
        chosen = self.worker.agree("Выбран", "Выбрана", "Выбрано")
        return (
            f"{chosen} как исполнитель с наименьшим приростом маршрута: "
            f"ближайшая альтернатива добавила бы {km:.1f} км."
        )

    def why_only_on_time(self) -> str:
        chosen = self.worker.agree("Выбран", "Выбрана", "Выбрано")
        only = self.worker.agree("единственный", "единственная", "единственное")
        return (
            f"{chosen} как {only}, кто успевает к {self.job.dat} "
            f"без нарушения окна и {self.shift.gen}."
        )

    def why_only_capable(self) -> str:
        only = self.worker.agree("Единственный", "Единственная", "Единственное")
        return f"{only} {self.worker.nom} {self.vocabulary.capable}."

    # ------------------------------------------------------ сводки и метрики

    def route_summary(
        self,
        name: str,
        mode_title: str,
        count: int,
        distance_km: float,
        travel: str,
        wait: str | None,
        load_percent: int,
        districts: list[str],
    ) -> str:
        text = (
            f"{name} ({mode_title}): {count} {self.job.counted(count)}, "
            f"{distance_km:.1f} км, {travel} в пути"
        )
        if wait:
            text += f", {wait} ожидания"
        loaded = self.shift.agree("загружен", "загружена", "загружено")
        text += f", {self.shift.nom} {loaded} на {load_percent}%."
        if districts:
            text += " Порядок задают временные окна: " + " → ".join(districts[:5]) + "."
        return text

    def route_empty(self, name: str) -> str:
        return f"{name}: {self.job.gen_pl} нет."

    def plan_summary(self, metrics, reasons: list[tuple[str, int]]) -> str:
        m = metrics
        parts = [
            f"Задействовано {m.workers_used} из {m.workers_total} {self.worker.gen_pl}. "
            f"Назначено {m.assigned} из {m.jobs_total} {self.job.gen_pl}."
        ]
        if m.urgent_total:
            parts.append(f"Срочных выполнено {m.urgent_assigned} из {m.urgent_total}.")
        if reasons:
            listed = ", ".join(f"{count} — {title}" for title, count in reasons)
            parts.append(f"Не назначено {sum(count for _, count in reasons)}: {listed}.")
            if m.extra_workers_needed:
                word = self.worker.counted(m.extra_workers_needed)
                parts.append(f"Чтобы выполнить всё, нужно ещё {m.extra_workers_needed} {word}.")
        else:
            parts.append(f"Все {self.job.nom_pl} распределены.")
        parts.append(
            f"Суммарный пробег {m.distance_total_km:.0f} км "
            f"({m.distance_per_job_km:.1f} км на {self.job.acc})."
        )
        return " ".join(parts)

    def replan_moved(self, count: int, job_id: str, before: str, after: str,
                     start_before: str | None, start_after: str | None) -> str:
        return (
            f"Переназначено {count} {self.job.counted(count)} "
            f"(например, {job_id}: {before} → {after}, "
            f"начало {start_before} → {start_after})."
        )

    def replan_shifted(self, count: int) -> str:
        jobs = plural(count, self.job.gen, self.job.gen_pl, self.job.gen_pl)
        return f"У {count} {jobs} сдвинулось время начала."

    def replan_rescheduled(self, count: int) -> str:
        jobs = plural(count, self.job.dat, self.job.dat_pl, self.job.dat_pl)
        return (
            f"По {count} {jobs} пришлось сдвинуть обещанное клиенту время — "
            "службе поддержки нужно предупредить."
        )

    def replan_totals(self, delta_km: float, delta_workers: int, workers_used: int) -> str:
        return (
            f"Пробег {delta_km:+.1f} км, {self.worker.gen_pl} {delta_workers:+d} "
            f"(стало {workers_used})."
        )

    def baseline_explanation(self) -> str:
        each = self.job.agree("каждый", "каждая", "каждое")
        first = self.worker.agree("первому подходящему", "первой подходящей", "первому подходящему")
        return (
            f"Базовый вариант: {self.job.nom_pl} в порядке поступления, "
            f"{each} — {first} {self.worker.dat}, без оптимизации маршрута."
        )

    def event_job_added(self, job_id: str, address: str, urgent: bool) -> str:
        if urgent:
            kind = self.job.agree("срочный", "срочная", "срочное")
        else:
            kind = self.job.agree("новый", "новая", "новое")
        return f"{kind} {self.job.nom} {job_id} ({address})"

    def event_job_cancelled(self, job_id: str) -> str:
        return f"отмена {self.job.gen} {job_id}"

    def event_worker_unavailable(self, name: str, time: str) -> str:
        unavailable = self.worker.agree("недоступен", "недоступна", "недоступно")
        return f"{name} {unavailable} с {time}"

    def window_closed(self, window_start: str, window_end: str, time: str) -> str:
        return (
            f"окно {self.job.gen} {window_start}–{window_end} уже закрылось "
            f"к моменту события {time}"
        )

    def job_exists(self, job_id: str) -> str:
        return f"{self.job.nom} {job_id} уже есть в сценарии"

    def already_started(self, job_id: str, time: str) -> str:
        done = self.job.agree("выполнен", "выполнена", "выполнено")
        return f"{self.job.nom} {job_id} к {time} уже выполняется или {done} — отменять нечего"

    def metric_title(self, key: str) -> str:
        """Подписи строк сравнения с базовым вариантом."""
        return {
            "workers_used": f"Задействовано {self.worker.gen_pl}",
            "distance_total_km": "Суммарный пробег, км",
            "distance_per_job_km": f"Пробег на {self.job.acc}, км",
            "assigned": f"Назначено {self.job.gen_pl}",
            "unassigned": f"Не назначено {self.job.gen_pl}",
            "urgent_assigned": "Назначено срочных",
            "travel_min_total": "Время в пути, мин",
            "wait_min_total": "Ожидание, мин",
            "late_risk": "Визитов с риском опоздания",
        }.get(key, key)


def for_domain(domain) -> Texts:
    """Шаблоны предметной области: её собственные, если она их задала, иначе общие."""
    own = getattr(domain, "texts", None)
    return own if own is not None else Texts(domain.vocabulary)
