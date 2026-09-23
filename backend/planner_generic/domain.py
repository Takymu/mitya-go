"""Предметная область, собранная из `domain.yaml` (docs/REFACTORING.md §4).

Каждый кирпичик можно взять отдельно: плагин, которому YAML хватает не во
всём, берёт отсюда словарь, скорости или очерёдность, а остальное пишет
кодом. Так устроен билайн: словарь, способы передвижения, классы
очерёдности и обед у него в YAML, а навык и требуемый транспорт — в коде,
потому что пришли из справочников ТЗ со своими названиями полей.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml
from pydantic import Field

from planner.core.domain import Break, Constraint, Consumable, PriorityClass
from planner.core.models import Job, Point, Scenario, Worker
from planner.core.texts import Noun, Texts, Vocabulary
from planner.core.timeutil import hhmm_to_min, min_to_hhmm
from planner.core.travel import INF, Segment, TravelPolicy, TravelProfile
from planner_generic.schema import DomainSpec

# ---------------------------------------------------------------- модели


class GenericJob(Job):
    """Задание области из YAML."""

    #: Какой допуск нужен исполнителю; None — любой подойдёт.
    capability: str | None = None
    #: Каким способом надо приехать; None — любым.
    required_mode: str | None = None
    #: Сколько каких расходников нужно.
    needs: dict[str, int] = Field(default_factory=dict)
    #: Класс очерёдности; None — класс по умолчанию.
    priority_class: str | None = None


class GenericWorker(Worker):
    """Исполнитель области из YAML."""

    capabilities: list[str] = Field(default_factory=list)
    #: Что взято с собой; чего нет в списке — берётся запас по умолчанию.
    stock: dict[str, int] = Field(default_factory=dict)


# ---------------------------------------------------------------- кирпичики


def load_spec(path: Path) -> DomainSpec:
    return DomainSpec.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def vocabulary(spec: DomainSpec) -> Vocabulary:
    v = spec.vocabulary
    return Vocabulary(
        job=Noun(**v.job.model_dump()),
        worker=Noun(**v.worker.model_dump()),
        shift=Noun(**v.shift.model_dump()),
        resources=Noun(**v.resources.model_dump()),
        base=v.base,
        compatibility=v.compatibility,
        capable=v.capable,
    )


def travel(spec: DomainSpec) -> TravelPolicy:
    profiles = {
        mode: TravelProfile(
            overhead_min=m.overhead_min,
            segments=tuple(Segment(INF if upto is None else upto, speed) for upto, speed in m.segments),
        )
        for mode, m in spec.modes.items()
    }
    titles = {mode: m.title for mode, m in spec.modes.items()}
    return TravelPolicy(profiles=profiles, osrm_profile=spec.osrm_profile, titles=titles)


def ui(spec: DomainSpec) -> dict:
    """Манифест для интерфейса: чем красить, что показывать, как спрашивать."""
    data = spec.ui.model_dump()
    data["legend"] = [
        {"key": key, "title": spec.ui.enums.get(spec.ui.color_by or "", {}).get(key, key), "color": color}
        for key, color in spec.ui.palette.items()
    ]
    return data


def priority_classes(spec: DomainSpec) -> list[PriorityClass]:
    return [
        PriorityClass(c.code, c.title, drop_penalty=c.drop_penalty, asap=c.asap)
        for c in spec.priority.classes
    ]


@dataclass
class ClassByField:
    """Класс очерёдности по полю задания `priority_class`."""

    classes: list[PriorityClass]
    default: str

    def of(self, job: Job) -> PriorityClass:
        by_code = {c.code: c for c in self.classes}
        return by_code.get(getattr(job, "priority_class", None) or self.default, by_code[self.default])


@dataclass
class WindowBreak:
    """Перерыв в окне — тем, чья доступность накрывает окно целиком."""

    start_min: int
    end_min: int
    duration_min: int

    def breaks(self, worker: Worker) -> list[Break]:
        if worker.available_from_min > self.start_min or worker.available_to_min < self.end_min:
            return []
        return [Break(self.start_min, self.end_min, self.duration_min)]


def breaks(spec: DomainSpec) -> WindowBreak | None:
    if spec.breaks is None:
        return None
    start, end = spec.breaks.window
    return WindowBreak(hhmm_to_min(start), hhmm_to_min(end), spec.breaks.duration_min)


# ---------------------------------------------------------------- ограничения


@dataclass
class CapabilityConstraint:
    """У исполнителя должен быть допуск, который требует задание."""

    items: dict[str, str]
    texts: Texts
    title: str = "Допуск"
    missing: str = "нет допуска"
    code: str = "capability"

    def _title(self, job) -> str:
        return self.items.get(job.capability, job.capability)

    def reject(self, worker, job) -> str | None:
        if job.capability is None or job.capability in worker.capabilities:
            return None
        return f"у {worker.name} нет допуска «{self._title(job)}»"

    def explain(self, worker, job) -> str:
        if job.capability is None:
            return f"{self.title} — не требуется"
        return f"{self.title} «{self._title(job)}» — есть"

    def nobody(self, job, workers) -> str:
        noun = self.texts.worker
        one = noun.agree("одного", "одной", "одного")
        return f"ни у {one} {noun.gen} нет допуска «{self._title(job)}»"


@dataclass
class ModeConstraint:
    """Если задание требует способ передвижения, у исполнителя должен быть он."""

    policy: TravelPolicy
    texts: Texts
    title: str = "Передвижение"
    missing: str = "нет нужного способа передвижения"
    code: str = "mode"

    def reject(self, worker, job) -> str | None:
        if job.required_mode is None or job.required_mode == worker.mode:
            return None
        return (
            f"нужно «{self.policy.title(job.required_mode)}», "
            f"у {worker.name} — «{self.policy.title(worker.mode)}»"
        )

    def explain(self, worker, job) -> str:
        if job.required_mode is None:
            return f"{self.title} — ограничения нет ({self.policy.title(worker.mode)})"
        return f"{self.title} — нужно «{self.policy.title(job.required_mode)}», так и есть"

    def nobody(self, job, workers) -> str:
        have = ", ".join(sorted({self.policy.title(w.mode) for w in workers}))
        return (
            f"нужно «{self.policy.title(job.required_mode)}», "
            f"а подходящие {self.texts.worker.nom_pl} передвигаются так: {have}"
        )


@dataclass
class StockConsumable:
    """Расходник: сколько нужно — в `needs` задания, сколько взято — в `stock` исполнителя."""

    kind: str
    title: str
    default_capacity: int

    def demand(self, job) -> int:
        return int(getattr(job, "needs", {}).get(self.kind, 0))

    def capacity(self, worker) -> int:
        return int(getattr(worker, "stock", {}).get(self.kind, self.default_capacity))


# ---------------------------------------------------------------- область целиком


@dataclass
class GenericDomain:
    id: str
    title: str
    vocabulary: Vocabulary
    travel: TravelPolicy
    priority: ClassByField
    breaks: WindowBreak | None
    constraints: list[Constraint] = field(default_factory=list)
    consumables: list[Consumable] = field(default_factory=list)
    job_model: type[Job] = GenericJob
    worker_model: type[Worker] = GenericWorker
    #: Манифест для интерфейса: чем красить, что показывать, как спрашивать.
    ui: dict = field(default_factory=dict)

    def universal_worker(self, scenario: Scenario) -> Worker:
        """Исполнитель со всеми допусками на самом быстром транспорте, работающий
        от самого раннего начала до самого позднего конца и с запасом на всё."""
        workers = scenario.workers
        fastest = max(self.travel.profiles, key=lambda m: self.travel.profiles[m].segments[-1].speed_kmh)
        capabilities = sorted({c for w in workers for c in getattr(w, "capabilities", [])} | {
            j.capability for j in scenario.jobs if getattr(j, "capability", None)
        })
        return self.worker_model(
            id="virtual",
            name=f"дополнительный {self.vocabulary.worker.nom}",
            mode=fastest,
            available_from=min_to_hhmm(min((w.available_from_min for w in workers), default=540)),
            available_to=min_to_hhmm(max((w.available_to_min for w in workers), default=1380)),
            start=Point(address=scenario.base.address, lat=scenario.base.lat, lon=scenario.base.lon),
            capabilities=capabilities,
            stock={c.kind: 10**6 for c in self.consumables},
        )


def build(spec: DomainSpec) -> GenericDomain:
    """Область целиком по описанию: допуски, способы передвижения, расходники."""
    words = vocabulary(spec)
    texts = Texts(words)
    policy = travel(spec)
    constraints: list[Constraint] = []
    if spec.capabilities is not None:
        constraints.append(
            CapabilityConstraint(
                items=spec.capabilities.items,
                texts=texts,
                title=spec.capabilities.title,
                missing=spec.capabilities.missing,
            )
        )
    constraints.append(ModeConstraint(policy=policy, texts=texts))
    return GenericDomain(
        id=spec.id,
        title=spec.title,
        ui=ui(spec),
        vocabulary=words,
        travel=policy,
        priority=ClassByField(priority_classes(spec), spec.priority.default),
        breaks=breaks(spec),
        constraints=constraints,
        consumables=[
            StockConsumable(kind, c.title, c.capacity) for kind, c in sorted(spec.consumables.items())
        ],
    )


def load(path: Path) -> GenericDomain:
    return build(load_spec(path))
