"""Канонические модели предметной области (DESIGN.md §3).

Всё ядро работает только с этими типами. Адаптеры (ingest/) переводят
в них внешние форматы; API отдаёт их же как JSON-схемы.

Соглашения:
* время — строки "HH:MM" (московское), внутри алгоритмов — минуты от полуночи;
* длительности — минуты (int);
* расстояния — километры (float) наружу, метры (int) внутри солвера;
* координаты — WGS84.
"""

from __future__ import annotations

from enum import Enum, StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, SerializeAsAny, TypeAdapter, model_validator

from .timeutil import hhmm_to_min

HHMM = Annotated[str, Field(pattern=r"^\d{1,2}:\d{2}$")]


def _plain_mode(value: Any) -> Any:
    """Режим передвижения хранится строкой, даже если пришёл перечислением.

    Предметная область вправе описывать свои режимы перечислением, но ядро
    сравнивает их как строки: иначе исполнитель, собранный в коде, и тот же
    исполнитель, прочитанный из JSON, различались бы при сравнении через `is`.
    """
    return value.value if isinstance(value, Enum) else value


Mode = Annotated[str, BeforeValidator(_plain_mode)]


class GeocodeQuality(StrEnum):
    EXACT = "exact"
    STREET = "street"
    DISTRICT = "district"
    MANUAL = "manual"
    NONE = "none"


class ReasonCode(StrEnum):
    """Причины, по которым заявка не назначена (DESIGN.md §10.2)."""

    #: Никто не подходит по совместимости; какое ограничение отсекло всех —
    #: в `Unassigned.params["constraint"]`.
    INCOMPATIBLE = "INCOMPATIBLE"
    #: Заданию нужно больше расходуемого ресурса, чем кто-либо берёт с собой.
    NO_CAPACITY = "NO_CAPACITY"
    AVAILABILITY = "AVAILABILITY"
    UNREACHABLE = "UNREACHABLE"
    NO_SLOT = "NO_SLOT"
    NO_COORDS = "NO_COORDS"
    CANCELLED = "CANCELLED"
    WORKER_UNAVAILABLE = "WORKER_UNAVAILABLE"
    MANUAL = "MANUAL"


class Base(BaseModel):
    model_config = ConfigDict(use_enum_values=False, extra="forbid")


class Point(Base):
    address: str
    lat: float | None = None
    lon: float | None = None

    @property
    def has_coords(self) -> bool:
        return self.lat is not None and self.lon is not None

    @property
    def coords(self) -> tuple[float, float]:
        if self.lat is None or self.lon is None:
            raise ValueError(f"нет координат у точки {self.address!r}")
        return self.lat, self.lon


class Job(Base):
    """Задание на выезд: адрес, окно, длительность работ.

    Предметная область наследует модель и добавляет свои поля (`job_model`).
    """

    id: str
    external_id: str = ""
    address: str
    address_normalized: str = ""
    district: str = ""
    lat: float | None = None
    lon: float | None = None
    geocode_quality: GeocodeQuality = GeocodeQuality.NONE

    service_min: int = Field(gt=0)
    window_start: HHMM
    window_end: HHMM
    attributes: dict[str, Any] = Field(default_factory=dict)

    @property
    def window_start_min(self) -> int:
        return hhmm_to_min(self.window_start)

    @property
    def window_end_min(self) -> int:
        return hhmm_to_min(self.window_end)

    @property
    def has_coords(self) -> bool:
        return self.lat is not None and self.lon is not None

    @property
    def coords(self) -> tuple[float, float]:
        if self.lat is None or self.lon is None:
            raise ValueError(f"нет координат у задания {self.id}")
        return self.lat, self.lon

    @property
    def label(self) -> str:
        return f"{self.id} ({self.address})"


class Worker(Base):
    """Исполнитель: стартовая точка, доступность и режим передвижения.

    Предметная область наследует модель и добавляет свои поля (`worker_model`).
    """

    id: str
    name: str
    #: Режим передвижения — ключ профиля скорости в предметной области.
    mode: Mode
    available_from: HHMM
    available_to: HHMM
    start: Point

    @property
    def available_from_min(self) -> int:
        return hhmm_to_min(self.available_from)

    @property
    def available_to_min(self) -> int:
        return hhmm_to_min(self.available_to)


class JobAddedEvent(Base):
    type: Literal["job_added"] = "job_added"
    time: HHMM
    #: Задание того типа, что у предметной области сценария (`job_model`).
    job: SerializeAsAny[Job]


class JobCancelledEvent(Base):
    type: Literal["job_cancelled"] = "job_cancelled"
    time: HHMM
    job_id: str


class WorkerUnavailableEvent(Base):
    type: Literal["worker_unavailable"] = "worker_unavailable"
    time: HHMM
    worker_id: str


def _event_job(event: Any, job_model: type[Job]) -> Any:
    if isinstance(event, dict) and event.get("type") == "job_added" and isinstance(event.get("job"), dict):
        return {**event, "job": job_model.model_validate(event["job"])}
    return event


def parse_event(data: dict, job_model: type[Job]) -> "Event":
    """Событие из JSON: новое задание — моделью предметной области."""
    return TypeAdapter(Event).validate_python(_event_job(data, job_model))


Event = Annotated[
    JobAddedEvent | JobCancelledEvent | WorkerUnavailableEvent,
    Field(discriminator="type"),
]


class ScenarioMeta(Base):
    source: str = ""
    generator_seed: int | None = None
    geocoder: str = ""
    notes: str = ""


class Scenario(Base):
    """Входные данные одного рабочего дня одного региона."""

    id: str
    #: Предметная область; пусто — единственная доступная.
    domain: str = ""
    name: str
    date: str
    base: Point
    jobs: list[SerializeAsAny[Job]] = Field(default_factory=list)
    workers: list[SerializeAsAny[Worker]] = Field(default_factory=list)
    events: list[Event] = Field(default_factory=list)
    meta: ScenarioMeta = Field(default_factory=ScenarioMeta)

    @model_validator(mode="before")
    @classmethod
    def _domain_models(cls, data: Any) -> Any:
        """Задания и исполнители — моделями предметной области сценария.

        В JSON у заявки билайна есть навык и требуемый транспорт; базовая
        модель ядра таких полей не знает и отвергла бы их. Поэтому словари
        разбираются моделями плагина, чей идентификатор записан в `domain`.
        """
        if not isinstance(data, dict):
            return data
        from planner.core import registry

        domain = registry.get(data["domain"]) if data.get("domain") else registry.default()
        data = dict(data)
        data["domain"] = domain.id
        data["jobs"] = [
            domain.job_model.model_validate(job) if isinstance(job, dict) else job
            for job in data.get("jobs", [])
        ]
        data["workers"] = [
            domain.worker_model.model_validate(worker) if isinstance(worker, dict) else worker
            for worker in data.get("workers", [])
        ]
        data["events"] = [
            _event_job(event, domain.job_model) for event in data.get("events", [])
        ]
        return data

    def job(self, job_id: str) -> Job:
        for o in self.jobs:
            if o.id == job_id:
                return o
        raise KeyError(f"нет задания {job_id}")

    def worker(self, worker_id: str) -> Worker:
        for e in self.workers:
            if e.id == worker_id:
                return e
        raise KeyError(f"нет исполнителя {worker_id}")

    @property
    def jobs_by_id(self) -> dict[str, Job]:
        return {o.id: o for o in self.jobs}

    @property
    def workers_by_id(self) -> dict[str, Worker]:
        return {e.id: e for e in self.workers}


class Stop(Base):
    """Одна остановка маршрута: заявка с рассчитанными временами."""

    job_id: str
    seq: int
    travel_km: float
    travel_min: int
    arrival: HHMM
    wait_min: int
    start: HHMM
    finish: HHMM
    locked: bool = False
    #: На сколько минут визит начат позже обещанного клиенту окна.
    #: Отлично от нуля только при перепланировании с разрешённым переносом;
    #: такой визит требует звонка от службы поддержки.
    late_min: int = 0


class Route(Base):
    worker_id: str
    stops: list[Stop] = Field(default_factory=list)
    distance_km: float = 0.0
    travel_min: int = 0
    work_min: int = 0
    wait_min: int = 0
    end_time: HHMM = "00:00"

    @property
    def job_ids(self) -> list[str]:
        return [s.job_id for s in self.stops]


class Unassigned(Base):
    job_id: str
    reason_code: ReasonCode
    #: Причина для диспетчера — полным предложением.
    reason: str
    #: Подробности для машины: какое ограничение, какой ресурс.
    params: dict[str, Any] = Field(default_factory=dict)
    #: Коротко — для значка в списке и сводки по плану.
    title: str = ""


class Metrics(Base):
    jobs_total: int = 0
    assigned: int = 0
    unassigned: int = 0
    #: Задания классов «как можно раньше» — у билайна это аварии.
    urgent_total: int = 0
    urgent_assigned: int = 0
    #: Сколько заданий каждого класса очерёдности всего и сколько назначено.
    jobs_by_priority: dict[str, int] = Field(default_factory=dict)
    assigned_by_priority: dict[str, int] = Field(default_factory=dict)
    workers_total: int = 0
    workers_used: int = 0
    distance_total_km: float = 0.0
    # Пробег на одну выполненную заявку. Без него сравнение с базовым вариантом
    # вводит в заблуждение: план, который везёт на 28 заявок больше, неизбежно
    # накатывает больше километров, хотя работает эффективнее.
    distance_per_job_km: float = 0.0
    distance_by_worker: dict[str, float] = Field(default_factory=dict)
    travel_min_total: int = 0
    work_min_total: int = 0
    wait_min_total: int = 0
    utilization_by_worker: dict[str, float] = Field(default_factory=dict)
    extra_workers_needed: int = 0
    late_risk: int = 0
    #: Сколько визитов перенесено за пределы обещанного окна (эксперты, п.2).
    rescheduled: int = 0


class PlanParams(Base):
    # «auto» — посчитать обоими способами и выбрать лучший по лексикографике
    # (заявки → инженеры → пробег). Нужен потому, что плата за выход инженера
    # на смену бесполезно искажает поиск, когда сократить штат всё равно нельзя.
    objective: Literal["auto", "min_workers", "min_distance"] = "auto"
    # Режим «auto» делит бюджет пополам между двумя прогонами, поэтому
    # значение ниже 20 с означает менее 10 с на попытку. На самом крупном
    # участке (Юго-Восток, 83 заявки и три удалённых кластера) этого мало:
    # при 7 с получается 8.1 км на заявку, при 10 с — 5.9. Замер — в README.
    time_limit_s: int = 20
    seed: int = 42
    stability_weight_m: int = 0
    breaks: bool = False
    #: Разрешить при перепланировании сдвинуть обещанное клиенту время.
    #: Эксперты (п.2): «при изменении расписания ранее озвученное клиенту
    #: время может быть скорректировано; коммуникация с клиентом в этом
    #: случае осуществляется службой поддержки». Применяется только к
    #: перепланированию: при первичном расчёте окно всегда жёсткое.
    allow_reschedule: bool = False
    travel_model: str = "haversine"


class Plan(Base):
    id: str
    scenario_id: str
    kind: Literal["optimized", "baseline"] = "optimized"
    params: PlanParams = Field(default_factory=PlanParams)
    planned_from: HHMM = "00:00"
    parent_plan_id: str | None = None
    event: Event | None = None
    routes: list[Route] = Field(default_factory=list)
    unassigned: list[Unassigned] = Field(default_factory=list)
    metrics: Metrics = Field(default_factory=Metrics)
    explanations: dict[str, Any] = Field(default_factory=dict)
    route_explanations: dict[str, str] = Field(default_factory=dict)
    plan_explanation: str = ""

    @property
    def routes_by_worker(self) -> dict[str, Route]:
        return {r.worker_id: r for r in self.routes}

    @property
    def assignment(self) -> dict[str, str]:
        """job_id -> worker_id для всех назначенных заявок."""
        return {s.job_id: r.worker_id for r in self.routes for s in r.stops}


class Violation(Base):
    """Нарушение ограничения, найденное валидатором (DESIGN.md §8)."""

    worker_id: str | None
    job_id: str | None
    code: str
    text: str


class Change(Base):
    job_id: str
    from_worker: str | None
    to_worker: str | None
    from_seq: int | None = None
    to_seq: int | None = None
    from_start: HHMM | None = None
    to_start: HHMM | None = None


class Diff(Base):
    event: Event
    before_plan_id: str
    after_plan_id: str
    changed: list[Change] = Field(default_factory=list)
    newly_assigned: list[str] = Field(default_factory=list)
    newly_unassigned: list[str] = Field(default_factory=list)
    removed: list[str] = Field(default_factory=list)
    added: list[str] = Field(default_factory=list)
    routes_changed: list[str] = Field(default_factory=list)
    locked_stops: int = 0
    metrics_before: Metrics = Field(default_factory=Metrics)
    metrics_after: Metrics = Field(default_factory=Metrics)
    summary: str = ""
