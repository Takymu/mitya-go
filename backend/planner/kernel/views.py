"""Модели чтения для интерфейса: аргументы и ответы запросов kernel.<имя>; минуты от полуночи, метры, тексты ключами."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from planner.kernel import FROZEN
from planner.kernel.api import Line
from planner.kernel.changes import Actor
from planner.kernel.evaluation import Explanation, Metric, Recommendation, Violation
from planner.kernel.messages import Message
from planner.kernel.records import Day, EngineerState, Event, Plan, Point, Route, Visit
from planner.kernel.settings import VariantParams
from planner.kernel.vocabulary import DAY_MIN, Window

SHIFT_MIN = 15

EngineerStatus = Literal["idle", "moving", "waiting", "onsite", "break", "done", "unavailable", "delayed"]
ChangeKind = Literal["moved", "shifted", "placed", "dropped", "reordered"]


class NoArgs(BaseModel):
    """Аргументы запроса без параметров: kernel.tree и kernel.settings."""

    model_config = FROZEN


class PlanArgs(BaseModel):
    """Аргументы kernel.plan: день и план; без plan_id выбранный план дня или день без плана."""

    model_config = FROZEN

    day_id: str = Field(min_length=1)
    plan_id: str | None = None


class PathsArgs(BaseModel):
    """Аргументы kernel.paths: день, план и необязательный список инженеров для загрузки геометрии частями."""

    model_config = FROZEN

    day_id: str = Field(min_length=1)
    plan_id: str | None = None
    engineer_ids: tuple[str, ...] | None = None


class DayArgs(BaseModel):
    """Аргументы kernel.day: день и секунда T; без at_s часы дня."""

    model_config = FROZEN

    day_id: str = Field(min_length=1)
    at_s: int | None = Field(default=None, ge=0, lt=DAY_MIN * 60)


class CardArgs(BaseModel):
    """Аргументы kernel.card: карточка заявки, инженера или, без обоих, всего плана."""

    model_config = FROZEN

    day_id: str = Field(min_length=1)
    plan_id: str | None = None
    order_id: str | None = None
    engineer_id: str | None = None


class CompareArgs(BaseModel):
    """Аргументы kernel.compare: план A, план B и порог сдвига по времени в минутах."""

    model_config = FROZEN

    a: str = Field(min_length=1)
    b: str = Field(min_length=1)
    shift_min: int = Field(default=SHIFT_MIN, ge=0, le=DAY_MIN)


class FieldArgs(BaseModel):
    """Аргументы kernel.field: день, секунда since_s и предел отметок на инженера."""

    model_config = FROZEN

    day_id: str = Field(min_length=1)
    since_s: int | None = Field(default=None, ge=0, lt=DAY_MIN * 60)
    limit_per_engineer: int = Field(default=500, ge=0, le=10_000)


class PlanRef(BaseModel):
    """План и версия, по которой посчитан ответ."""

    model_config = FROZEN

    id: str
    version: int


class FieldMark(BaseModel):
    """Отметка GPS инженера: секунда дня и координаты."""

    model_config = FROZEN

    t_s: int
    lat: float
    lon: float
    accuracy_m: float | None = None
    speed_kmh: float | None = None


class FieldStatus(BaseModel):
    """Последний факт статуса визита: статус, заявка и секунда дня."""

    model_config = FROZEN

    status: str
    order_id: str
    t_s: int


class FieldEngineer(BaseModel):
    """Факты с поля по инженеру: отметки GPS в порядке времени, последний статус и секунда последней отметки."""

    model_config = FROZEN

    engineer_id: str
    marks: tuple[FieldMark, ...]
    status: FieldStatus | None
    last_mark_s: int | None


class FieldView(BaseModel):
    """Факты с поля дня по инженерам: отметки GPS и последний факт статуса, без планового расписания."""

    model_config = FROZEN

    engineers: dict[str, FieldEngineer]


class OrderView(BaseModel):
    """Заявка для карты, очереди и карточки: точка, поля входных данных, сведённые окно и минуты работы."""

    model_config = FROZEN

    id: str
    point: Point | None
    fields: dict[str, Any]
    window: Window | None
    service_min: int | None


class EngineerView(BaseModel):
    """Инженер для карты, списка и расписания: вид транспорта с учётом машины, старт, готовность и окно смены."""

    model_config = FROZEN

    id: str
    name: str
    mode: str
    vehicle_id: str | None
    fields: dict[str, Any]
    start: Point | None
    ready_at: int | None
    window: Window | None


class Unplaced(BaseModel):
    """Заявка, не поставленная в этом расчёте, и главная строка объяснения, первая по порядку конфига."""

    model_config = FROZEN

    order_id: str
    reason: Message | None


class Edit(BaseModel):
    """Правка из журнала дня: номер записи, время ISO, кто, имя команды (оно же ключ подписи) и что она отменяет."""

    model_config = FROZEN

    seq: int
    at: str
    actor: Actor
    action: str
    reverts: int | None


class PlanView(BaseModel):
    """План для Планирования и Дня: записи дня, плановое расписание валидатора, непоставленные, нарушения, правки."""

    model_config = FROZEN

    day: Day
    plan: Plan | None
    orders: tuple[OrderView, ...]
    engineers: tuple[EngineerView, ...]
    routes: dict[str, Route]
    unassigned: tuple[Unplaced, ...]
    violations: tuple[Violation, ...]
    metrics: tuple[Metric, ...]
    instance_hash: str
    edits: tuple[Edit, ...]
    undo: Edit | None
    redo: Edit | None


class EngineerNow(BaseModel):
    """Инженер в секунду T: занятие, текущая или следующая заявка, минута смены занятия и состояние дня базы."""

    model_config = FROZEN

    status: EngineerStatus
    order_id: str | None
    until: int | None
    state: EngineerState


class DriftView(BaseModel):
    """Ожидающий ответа автоматический черновик плана и причина пересчёта."""

    model_config = FROZEN

    plan: PlanRef
    reason: Message


class DayView(BaseModel):
    """День в секунду T: инженеры, пул, фактическое расписание, события и ожидающий черновик автопересчёта."""

    model_config = FROZEN

    day_id: str
    at_s: int
    clock_s: int
    basis: int
    plan: PlanRef | None
    pool: tuple[str, ...]
    engineers: dict[str, EngineerNow]
    actual: dict[str, Route]
    events: tuple[Event, ...]
    drift: DriftView | None = None


class PlanRow(BaseModel):
    """Строка плана в дереве: запись плана, показатели для подсказки и признак рекомендуемого в группе из 2 и больше."""

    model_config = FROZEN

    plan: Plan
    metrics: tuple[Metric, ...]
    recommended: bool = False
    stale: bool = False
    edited: bool = False
    recomputed: bool = False
    stale_reason: Message | None = None


class DayNode(BaseModel):
    """Проект в дереве: день участка и его планы по порядку создания."""

    model_config = FROZEN

    day: Day
    plans: tuple[PlanRow, ...]


class Folder(BaseModel):
    """Папка дерева по Day.folder; name None собирает проекты без папки."""

    model_config = FROZEN

    name: str | None
    days: tuple[DayNode, ...]


class PlanTree(BaseModel):
    """Левая панель: папки, в них проекты (дни) по дате, в проектах планы."""

    model_config = FROZEN

    folders: tuple[Folder, ...]


class MetricDelta(BaseModel):
    """Показатель в A и B, разница B - A и оценка по better; None, если у плана такого показателя нет."""

    model_config = FROZEN

    key: str
    label: Message
    unit: str
    better: Literal["higher", "lower"] | None
    a: float | None
    b: float | None
    delta: float | None
    verdict: Literal["better", "worse", "same"] | None


class Flow(BaseModel):
    """Лента потока: заявки, которые в A у инженера source, а в B у target; None значит не поставлены."""

    model_config = FROZEN

    source: str | None
    target: str | None
    orders: tuple[str, ...]


class VisitChange(BaseModel):
    """Изменение заявки от A к B с визитами обоих планов: передача, сдвиг от порога, постановка, снятие, порядок."""

    model_config = FROZEN

    order_id: str
    kind: ChangeKind
    source: str | None
    target: str | None
    before: Visit | None
    after: Visit | None


class CompareView(BaseModel):
    """Сравнение A и B: цели и ограничения со знаком, поток заявок, изменения визитов и одно число изменений."""

    model_config = FROZEN

    a: PlanRef
    b: PlanRef
    metrics: tuple[MetricDelta, ...]
    violations_added: tuple[Violation, ...]
    violations_resolved: tuple[Violation, ...]
    flows: tuple[Flow, ...]
    visits: tuple[VisitChange, ...]
    changes: int
    orders: int
    engineers: int
    touched: tuple[str, ...]


class Detour(BaseModel):
    """Объезд: инженера сорвали с пути в секунду at_s в точке point, line это пройденный путь до неё."""

    model_config = FROZEN

    at_s: int
    point: Point
    line: Line


class PathsView(BaseModel):
    """Линии маршрутов плана для карты: у инженера отрезок i ведёт к визиту i; точки линии [широта, долгота]."""

    model_config = FROZEN

    plan: PlanRef | None
    legs: dict[str, tuple[Line, ...]]
    detours: dict[str, tuple[Detour, ...]] = {}
    estimated: dict[str, tuple[bool, ...]] = {}


class CardView(BaseModel):
    """Карточка инспектора: строки объяснений и рекомендации с командой, по порядку конфига."""

    model_config = FROZEN

    explanations: tuple[Explanation, ...]
    recommendations: tuple[Recommendation, ...]


class SettingsView(BaseModel):
    """Умолчания нового плана и окна "Настроить": параметры без ключей деплойера, плагины-стражи и схема kernel."""

    model_config = FROZEN

    params: VariantParams
    required: tuple[str, ...]
    kernel_schema: dict[str, Any]
