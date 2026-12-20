"""API плагина: register(api), точки расширения с правилами вызова, хуки жизненного цикла и вид данных."""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Protocol, TypeVar

from pydantic import TypeAdapter

from planner.kernel.changes import Actor, Block, Change, CommandCall, Reply
from planner.kernel.evaluation import Evaluation, Explanation, Metric, Recommendation, Violation
from planner.kernel.manifest import Manifest, QuerySpec
from planner.kernel.messages import Message
from planner.kernel.records import (
    DayState,
    Engineer,
    Event,
    Order,
    Plan,
    Point,
    PositionFact,
    RecordType,
    Route,
    StatusFact,
)
from planner.kernel.settings import KernelSettings
from planner.kernel.terms import Constraint, Objective
from planner.kernel.vocabulary import Instance, Solution, Supports, TravelMatrix

FIRST = "first"
SELECT = "select"
SUM = "sum"
COLLECT = "collect"

STEPS = ("import", "event", "assemble", "solve", "validate", "commit", "select", "command")
HOOKS = frozenset({*(f"before:{step}" for step in STEPS), "after:import", "after:event", "after:command"})

R = TypeVar("R")
T_co = TypeVar("T_co", covariant=True)

Line = tuple[tuple[float, float], ...]
FILE_NAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._-]{0,127}")
UPLOAD_NAME = re.compile(r"[^\W_][\w .()-]{0,127}")


@dataclass(frozen=True)
class EstimatedLine:
    """Линия пути, содержащая оценённую геометрию."""

    points: Line

    def __iter__(self):
        """Allow consumers of either kind of line to iterate over coordinates."""
        return iter(self.points)


@dataclass(frozen=True)
class StartPoint:
    """Ответ поставщика start-point: откуда инженер выезжает и с какой минуты готов."""

    point: Point
    ready_at: int | None = None


@dataclass(frozen=True)
class Arrival:
    """Добавочные минуты у точки при прибытии и отъезде; park и tried (проверенные места) даёт только sample."""

    arrive_min: int = 0
    leave_min: int = 0
    park: Point | None = None
    tried: tuple[Point, ...] = ()


@dataclass(frozen=True)
class Nodes:
    """Узлы сборки: точки, узел заявки и старта, матрицы по видам транспорта уже с минутами arrival."""

    points: tuple[Point, ...]
    order_node: Mapping[str, int]
    start_node: Mapping[str, int]
    travel: Mapping[str, TravelMatrix]


@dataclass(frozen=True)
class Outcome:
    """Расчёт без записи: план, экземпляр, ответ движка, оценка и черновые изменения, которые станут слоем плана."""

    plan: Plan
    instance: Instance
    solution: Solution
    evaluation: Evaluation
    changes: tuple[Change, ...] = ()


@dataclass(frozen=True)
class Moment:
    """Что видит хук: имя хука и данные шага, которые к этому моменту есть."""

    hook: str
    event: Event | None = None
    command: CommandCall | None = None
    plan: Plan | None = None
    instance: Instance | None = None
    solution: Solution | None = None
    evaluation: Evaluation | None = None


@dataclass(frozen=True)
class Export:
    """Выгрузка плана файлом."""

    filename: str
    media_type: str
    content: bytes


class Cancel(Protocol):
    """Флаг отмены длинной операции; threading.Event подходит."""

    def is_set(self) -> bool: ...


Progress = Callable[[Solution], None]


class View(Protocol):
    """Доступ в одном вызове: день, план, настройки и службы базы; note и report только сообщают базе."""

    @property
    def actor(self) -> Actor: ...

    @property
    def day(self) -> DayState: ...

    @property
    def plan(self) -> Plan | None: ...

    @property
    def events(self) -> tuple[Event, ...]: ...

    @property
    def replanning(self) -> bool: ...

    @property
    def settings(self) -> Mapping[str, Any]: ...

    @property
    def kernel(self) -> KernelSettings: ...

    @property
    def supports(self) -> Supports | None: ...

    @property
    def now(self) -> str: ...

    @property
    def base_url(self) -> str: ...

    @property
    def cancel(self) -> Cancel: ...

    def get(self, kind: type[R], id: str) -> R | None: ...

    def all(self, kind: type[R]) -> Iterable[R]: ...

    def provided(self, capability: str) -> bool: ...

    def query(self, capability: str, key: str, args: Mapping[str, Any], version: int | None = None) -> Any: ...

    def start_point(self, engineer: Engineer) -> StartPoint | None: ...

    def duration(self, order: Order) -> int | None: ...

    def travel(
        self, mode: str, points: Sequence[Point], orders: Sequence[str | None] | None = None
    ) -> TravelMatrix | None: ...

    def path(self, mode: str, points: Sequence[Point]) -> tuple[Line, ...]: ...

    def arrival(self, mode: str, point: Point, at: int, seed: int) -> Arrival: ...

    def instance(self) -> Instance: ...

    def evaluate(
        self,
        routes: Mapping[str, Sequence[str]],
        changes: Sequence[Change] = (),
        only: Collection[str] | None = None,
    ) -> Evaluation: ...

    def replan(
        self, events: Sequence[Event], changes: Sequence[Change] = (), time_limit_s: int | None = None
    ) -> Outcome | Block: ...

    def explain(self, evaluation: Evaluation) -> tuple[Explanation, ...]: ...

    def actual(self) -> Mapping[str, Route]: ...

    def text(self, message: Message) -> str: ...

    def note(self, message: Message) -> None: ...

    def report(self, fraction: float, message: Message | None = None) -> None: ...


class Engine(Protocol):
    """Движок: решает экземпляр, отдаёт лучшие ответы в progress, отмену читает в view.cancel, сбой это исключение."""

    def solve(self, instance: Instance, progress: Progress, view: View) -> Solution: ...


class StartPointProvider(Protocol):
    """start-point: старт инженера, который ещё не выехал; None передаёт вопрос следующему."""

    def __call__(self, engineer: Engineer, view: View) -> StartPoint | None: ...


class TravelProvider(Protocol):
    """travel-time:<вид>: матрица среднего по часу отправления и линии отрезков пути; None передаёт вопрос дальше."""

    def matrix(self, points: Sequence[Point], view: View) -> TravelMatrix | None: ...

    def path(self, points: Sequence[Point], view: View) -> Sequence[Line | EstimatedLine | None] | None: ...


class DurationProvider(Protocol):
    """duration: минуты работы по заявке; None передаёт вопрос следующему."""

    def __call__(self, order: Order, view: View) -> int | None: ...


class ArrivalProvider(Protocol):
    """arrival:<вид>: ожидаемые минуты у точек (orders: заявка точки или None) и случайный исход для симуляции."""

    def expected(self, points: Sequence[Point], orders: Sequence[str | None], view: View) -> Sequence[Arrival]: ...

    def sample(self, point: Point, at: int, seed: int, view: View) -> Arrival: ...


class InitialProvider(Protocol):
    """initial: стартовое решение по узлам сборки; None передаёт вопрос дальше, без ответов берётся план-основа."""

    def __call__(self, view: View, nodes: Nodes) -> Mapping[str, Sequence[str]] | None: ...


class ActorResolver(Protocol):
    """actor: действующее лицо по токену устройства из запроса; None передаёт вопрос дальше."""

    def __call__(self, token: str, view: View) -> Actor | None: ...


class Contributor(Protocol[T_co]):
    """constraints и objective: пункты словаря по узлам сборки."""

    def __call__(self, view: View, nodes: Nodes) -> Iterable[T_co]: ...


class EvaluationReader(Protocol[T_co]):
    """checks, explanations, recommendations, metrics: читают оценку плана."""

    def __call__(self, evaluation: Evaluation, view: View) -> Iterable[T_co]: ...


ConstraintSource = Contributor[Constraint]
ObjectiveSource = Contributor[Objective]
Check = EvaluationReader[Violation]
Explainer = EvaluationReader[Explanation]
Recommender = EvaluationReader[Recommendation]
MetricSource = EvaluationReader[Metric]


class CommandHandler(Protocol):
    """commands и operations: изменения по аргументам, они же с итогом для клиента, или блок с причиной."""

    def __call__(self, args: Mapping[str, Any], view: View) -> Sequence[Change] | Reply | Block: ...


class QueryHandler(Protocol):
    """queries: ответ JSON на запрос интерфейса или другого плагина, без изменений."""

    def __call__(self, args: Mapping[str, Any], view: View) -> Any: ...


@dataclass(frozen=True)
class Query:
    """Запрос между плагинами: обработчик, модели аргументов и ответа и версия; схема в Manifest.queries[key]."""

    handler: QueryHandler
    args: Any
    answer: Any
    version: int = 1


def query_spec(args: Any, answer: Any, version: int = 1) -> QuerySpec:
    """Запись Manifest.queries из моделей запроса: JSON Schema аргументов и ответа."""
    return QuerySpec(
        version=version, args=TypeAdapter(args).json_schema(), answer=TypeAdapter(answer).json_schema()
    )


class IntakeHandler(Protocol):
    """intake: сырое тело внешнего производителя (трекер, телефон) в изменения или блок с причиной."""

    def __call__(self, body: bytes, headers: Mapping[str, str], view: View) -> Sequence[Change] | Reply | Block: ...


class Importer(Protocol):
    """importers: записи дня view.day из файлов; имя по FILE_NAME, пустое содержимое это встроенный набор плагина."""

    def __call__(self, files: Mapping[str, bytes], view: View) -> Sequence[Change] | Block: ...


class Exporter(Protocol):
    """exporters: файл с планом вида."""

    def __call__(self, view: View) -> Export: ...


class FieldSource(Protocol):
    """field-sources: факты с поля в окне [since_s, until_s) по возрастанию времени."""

    def __call__(self, since_s: int, until_s: int, view: View) -> Sequence[PositionFact | StatusFact]: ...


class Attempt(Protocol):
    """Один расчёт стратегии без записи: черновые изменения, стартовое решение, свой бюджет; после отмены Block."""

    def __call__(
        self,
        changes: Sequence[Change] = (),
        initial: Mapping[str, Sequence[str]] | None = None,
        time_limit_s: int | None = None,
    ) -> Outcome | Block: ...


class Strategy(Protocol):
    """strategy: ведёт расчёт попытками; None передаёт расчёт следующей стратегии."""

    def __call__(self, attempt: Attempt, view: View) -> Outcome | Block | None: ...


class Hook(Protocol):
    """Хук шага: блок с причиной (только before), изменения или None."""

    def __call__(self, moment: Moment, view: View) -> Block | Sequence[Change] | None: ...


class PluginApi(Protocol):
    """register(api): регистрация, настройки default и deployer, папки данных (чтение) и кэша, возможности движка."""

    @property
    def plugin_id(self) -> str: ...

    @property
    def settings(self) -> Mapping[str, Any]: ...

    @property
    def data_dir(self) -> Path: ...

    @property
    def cache_dir(self) -> Path: ...

    def add(self, point: str, contribution: object, key: str = "") -> None: ...

    def on(self, hook: str, handler: Hook) -> None: ...

    def set_supports(self, supports: Supports) -> None: ...


class Plugin(Protocol):
    """Модуль плагина: MANIFEST и register(api)."""

    MANIFEST: Manifest

    def register(self, api: PluginApi) -> None: ...


@dataclass(frozen=True)
class ExtensionPoint:
    """Точка расширения: правило вызова, контракт вклада и есть ли ключ регистрации."""

    rule: str
    contract: type
    keyed: bool = False


POINTS: Mapping[str, ExtensionPoint] = MappingProxyType({
    "start-point": ExtensionPoint(FIRST, StartPointProvider),
    "travel-time": ExtensionPoint(FIRST, TravelProvider, keyed=True),
    "duration": ExtensionPoint(FIRST, DurationProvider),
    "initial": ExtensionPoint(FIRST, InitialProvider),
    "actor": ExtensionPoint(FIRST, ActorResolver),
    "engine": ExtensionPoint(SELECT, Engine),
    "strategy": ExtensionPoint(FIRST, Strategy),
    "objective": ExtensionPoint(SUM, Contributor),
    "arrival": ExtensionPoint(SUM, ArrivalProvider, keyed=True),
    "constraints": ExtensionPoint(COLLECT, Contributor),
    "checks": ExtensionPoint(COLLECT, EvaluationReader),
    "explanations": ExtensionPoint(COLLECT, EvaluationReader),
    "recommendations": ExtensionPoint(COLLECT, EvaluationReader),
    "metrics": ExtensionPoint(COLLECT, EvaluationReader),
    "commands": ExtensionPoint(COLLECT, CommandHandler, keyed=True),
    "operations": ExtensionPoint(COLLECT, CommandHandler, keyed=True),
    "queries": ExtensionPoint(COLLECT, QueryHandler, keyed=True),
    "intake": ExtensionPoint(COLLECT, IntakeHandler, keyed=True),
    "importers": ExtensionPoint(COLLECT, Importer, keyed=True),
    "exporters": ExtensionPoint(COLLECT, Exporter, keyed=True),
    "field-sources": ExtensionPoint(COLLECT, FieldSource, keyed=True),
    "records": ExtensionPoint(COLLECT, RecordType),
})
