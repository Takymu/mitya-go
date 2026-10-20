"""Вид исполнения: один на вызов, читает реестр Б2 и хранилище Б3, службы идут в сборку Б4, валидатор Б6 и расчёт Б5."""

from __future__ import annotations

import copy
import threading
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import cached_property
from types import MappingProxyType
from typing import Any, TypeVar

from pydantic import TypeAdapter, ValidationError

from planner.kernel import KERNEL
from planner.kernel.api import Arrival, Cancel, EstimatedLine, Line, Outcome, Query, StartPoint, View
from planner.kernel.changes import Actor, Block, Change, Put
from planner.kernel.evaluation import Evaluation, Explanation
from planner.kernel.messages import Message, Param, message
from planner.kernel.records import DayState, Engineer, Event, Order, Plan, Point, PositionFact, Route, StatusFact
from planner.kernel.runtime import assembly, loader, store, validator
from planner.kernel.runtime.assembly import Assembled
from planner.kernel.runtime.loader import Registry
from planner.kernel.runtime.store import Records, Store
from planner.kernel.settings import KernelSettings, Layer, VariantParams
from planner.kernel.vocabulary import Instance, Supports, TravelMatrix

R = TypeVar("R")
T = TypeVar("T")
MEMORY = 16
DAY_KINDS = (StatusFact, PositionFact, Order, Event)
VIEW_MEMBERS = frozenset(name for name in dir(View) if not name.startswith("_"))


@dataclass(frozen=True)
class Runtime:
    """Корень исполнения: хранилище, реестр по набору плагинов, слой деплойера и часы ISO для Entry.at и view.now."""

    store: Store
    registry: Callable[[tuple[str, ...]], Registry]
    deployer: Layer
    clock: Callable[[], str]
    base_url: str = ""
    on_plan_commit: Callable[[Runtime, Plan], None] | None = None


@dataclass(frozen=True)
class RuntimeView:
    """View одного вызова: settings для plugin_id, scoped даёт PluginView, drafting это расчёт нового плана от plan."""

    registry: Registry
    store: Store
    actor: Actor
    day: DayState
    params: VariantParams
    settings: Mapping[str, Any]
    kernel: KernelSettings
    now: str
    base_url: str = ""
    plan: Plan | None = None
    events: tuple[Event, ...] = ()
    replanning: bool = False
    supports: Supports | None = None
    changes: tuple[Change, ...] = ()
    plugin_id: str = KERNEL
    lang: str = "ru"
    cancel: Cancel = field(default_factory=threading.Event)
    on_note: Callable[[Message], None] | None = None
    on_report: Callable[[float, Message | None], None] | None = None
    layer_id: str | None = None
    drafting: bool = False
    memory: list[tuple[tuple[Any, ...], Any]] = field(default_factory=list, compare=False, repr=False)

    def scoped(self, plugin_id: str) -> View:
        """Вид плагина plugin_id с его settings из loader.plugin_settings; это Scope для loader.first и collect."""
        settings = copy.deepcopy(dict(loader.plugin_settings(self.registry, self.params, plugin_id)))
        return PluginView(replace(self, plugin_id=plugin_id, settings=settings))

    def get(self, kind: type[R], id: str) -> R | None:
        """Запись из store.records(day, plan, basis, changes)."""
        return self.records.get(kind, id)

    def all(self, kind: type[R]) -> Iterable[R]:
        """Записи вида дня и global из store.records(day, plan, basis, changes)."""
        return self.records.all(kind)

    def provided(self, capability: str) -> bool:
        """Есть ли включённый поставщик: registry.provider(capability) не None."""
        return self.registry.provider(capability) is not None

    def query(self, capability: str, key: str, args: Mapping[str, Any], version: int | None = None) -> Any:
        """Запрос Query key первого поставщика способности (и версии), проверка run_query; поставщика нет: None."""
        handlers = self.registry.at("queries", key)
        handler = next((item for item in handlers if self._serves(item, capability, version)), None)
        if handler is None:
            return None
        return run_query(handler.value, handler.name, args, self.scoped(handler.plugin_id))

    def _serves(self, item: loader.Contribution, capability: str, version: int | None) -> bool:
        typed = isinstance(item.value, Query) and version in (None, item.value.version)
        return typed and loader.provides(self.registry, item.plugin_id, capability)

    def start_point(self, engineer: Engineer) -> StartPoint | None:
        """Точка start-point по правилу first."""
        return loader.first(self.registry, "start-point", self.scoped, lambda provider, view: provider(engineer, view))

    def duration(self, order: Order) -> int | None:
        """Точка duration по правилу first."""
        return loader.first(self.registry, "duration", self.scoped, lambda provider, view: provider(order, view))

    def travel(
        self, mode: str, points: Sequence[Point], orders: Sequence[str | None] | None = None
    ) -> TravelMatrix | None:
        """travel-time:<mode> по правилу first, плюс сумма arrival:<mode>.expected при i != j и ненулевом расстоянии."""
        places = tuple(points)
        owners = tuple(orders) if orders is not None else (None,) * len(places)
        key = ("travel", self.registry, self.params, self.plan_layer, self.day.basis, self.changes)
        return self._remembered((*key, mode, places, owners), lambda: self._travel(mode, places, owners))

    def _travel(self, mode: str, places: tuple[Point, ...], owners: tuple[str | None, ...]) -> TravelMatrix | None:
        matrix = loader.first(
            self.registry, "travel-time", self.scoped, lambda provider, view: provider.matrix(places, view), key=mode
        )
        if matrix is None:
            return None
        answers = loader.collect(
            self.registry,
            "arrival",
            self.scoped,
            lambda provider, view: tuple(provider.expected(places, owners, view)),
            key=mode,
        )
        return with_arrivals(matrix, tuple(arrivals for _, arrivals in answers))

    def path(self, mode: str, points: Sequence[Point]) -> tuple[Line, ...]:
        """Линии отрезков от travel-time:<mode>; где поставщик молчит, прямая."""
        return self.traced(mode, points)[0]

    def traced(self, mode: str, points: Sequence[Point]) -> tuple[tuple[Line, ...], tuple[bool, ...]]:
        """Линии path и признак оценки по отрезкам с сохранением происхождения геометрии поставщика."""
        places = tuple(points)
        legs = tuple(zip(places, places[1:]))
        lines = loader.first(
            self.registry, "travel-time", self.scoped, lambda provider, view: provider.path(places, view), key=mode
        )
        drawn = (*(lines or ()), *(None,) * len(legs))[: len(legs)]
        resolved = tuple(line.points if isinstance(line, EstimatedLine) else line for line in drawn)
        straight = tuple(((start.lat, start.lon), (end.lat, end.lon)) for start, end in legs)
        return (
            tuple(line if line is not None else plain for line, plain in zip(resolved, straight)),
            tuple(line is None or isinstance(line, EstimatedLine) for line in drawn),
        )

    def arrival(self, mode: str, point: Point, at: int, seed: int) -> Arrival:
        """Сумма минут arrival:<mode>.sample по порядку конфига, park и tried от первого ответа."""
        sampled = loader.collect(
            self.registry,
            "arrival",
            self.scoped,
            lambda provider, view: provider.sample(point, at, seed, view),
            key=mode,
        )
        answers = tuple(answer for _, answer in sampled)
        if not answers:
            return Arrival()
        return replace(
            answers[0],
            arrive_min=sum(answer.arrive_min for answer in answers),
            leave_min=sum(answer.leave_min for answer in answers),
        )

    def instance(self) -> Instance:
        """assembly.assemble без движка: сведённый словарь всех включённых плагинов до свёртки ярусов, копией."""
        instance = self._assembled().instance
        return copy.deepcopy(instance, {id(matrix): matrix for matrix in _matrices(instance)})

    def evaluate(
        self,
        routes: Mapping[str, Sequence[str]],
        changes: Sequence[Change] = (),
        only: Collection[str] | None = None,
    ) -> Evaluation:
        """Сборка на копии с changes (факты и заявки строят день заново), validator, with_plugins; plan это _base."""
        draft = replace(self, plan=self._base(), layer_id=self.plan_layer, changes=self.changes + tuple(changes))
        if any(issubclass(_kind(change), DAY_KINDS) for change in changes):
            from planner.kernel.runtime import day

            draft = replace(draft, day=day.redrawn(self, draft.records))
        assembled = draft._assembled()
        previous = self.store.cached(self.plan.id, self.plan.version) if self.plan else None
        evaluation = validator.evaluate(routes, assembled.instance, assembled.nodes, draft.day, only, previous)
        return validator.with_plugins(evaluation, self.registry, draft.scoped)

    def replan(
        self, events: Sequence[Event], changes: Sequence[Change] = (), time_limit_s: int | None = None
    ) -> Outcome | Block:
        """day.replan: расчёт на копии дня без записи, состояние копии в минуту первого события, свой бюджет секунд."""
        from planner.kernel.runtime import day

        return day.replan(self, events, changes, time_limit_s)

    def explain(self, evaluation: Evaluation) -> tuple[Explanation, ...]:
        """Точка explanations по правилу collect, каждому плагину свой вид."""
        sealed = replace(
            evaluation, routes=MappingProxyType(dict(evaluation.routes)), cost=MappingProxyType(dict(evaluation.cost))
        )
        answers = loader.collect(
            self.registry, "explanations", self.scoped, lambda explainer, view: tuple(explainer(sealed, view))
        )
        return tuple(line for _, lines in answers for line in lines)

    def actual(self) -> Mapping[str, Route]:
        """store.actual_routes по фактам дня до view.day.at_s."""
        return MappingProxyType(dict(store.actual_routes(self.records, self.day.at_s)))

    def text(self, message: Message) -> str:
        """Перевод на языке lang по loader.dictionaries; нет ключа: сам ключ."""
        namespace, _, key = message.key.partition(".")
        template = loader.dictionaries(self.registry, self.lang).get(namespace, {}).get(key)
        if template is None:
            return message.key
        return render(template, message.params, self.lang)

    def note(self, message: Message) -> None:
        """Заметка в Plan.notes текущего расчёта через on_note; без расчёта не пишется."""
        if self.on_note is not None:
            self.on_note(message)

    def report(self, fraction: float, message: Message | None = None) -> None:
        """Ход длинной операции через on_report; вне операции не пишется."""
        if self.on_report is not None:
            self.on_report(fraction, message)

    @property
    def plan_layer(self) -> str | None:
        """План, чьи слои и слои предков видят записи вида: layer_id, иначе view.plan."""
        return self.layer_id or (self.plan.id if self.plan else None)

    def _base(self) -> Plan | None:
        """План, от которого считается цена правок: в расчёте view.plan, иначе родитель плана на его basis."""
        if self.drafting or self.plan is None:
            return self.plan
        if self.kernel.from_scratch or self.plan.parent_id is None:
            return None
        plan = self.plan
        key = ("base", self.store, plan.day_id, plan.parent_id, plan.basis)
        return self._remembered(
            key, lambda: self.store.records(plan.day_id, None, plan.basis).get(Plan, plan.parent_id)
        )

    def _assembled(self) -> Assembled:
        """Сборка без движка на записях этого вида, одна на равные входы; отказ сборки это ValueError с Message."""
        key = (self.registry, self.params, self.kernel, self.day, self.plan, self.plan_layer, self.changes, self.events)
        return self._remembered(("assembled", *key, self.replanning, self.supports), self._assemble)

    def _assemble(self) -> Assembled:
        assembled = assembly.assemble(self.registry, self, self.scoped)
        if isinstance(assembled, Message):
            raise ValueError(assembled)
        return assembled

    def _remembered(self, key: tuple[Any, ...], build: Callable[[], T]) -> T:
        """Значение по равному ключу из памяти вида, общей у его копий replace, иначе build с записью в память."""
        found = next((value for known, value in self.memory if known == key), _MISSING)
        if found is not _MISSING:
            return found
        value = build()
        self.memory[:] = [*self.memory[1 - MEMORY :], (key, value)]
        return value

    @cached_property
    def records(self) -> Records:
        """Записи дня на запись журнала day.basis со слоями плана layer_id и черновыми изменениями, один раз на вид."""
        return self.store.records(self.day.day_id, self.plan_layer, self.day.basis, self.changes)


_MISSING = object()


def _matrices(instance: Instance) -> tuple[tuple[tuple[int, ...], ...], ...]:
    """Матрицы словаря из кортежей чисел: копия их не меняет, поэтому deepcopy их не обходит."""
    travel = (matrix for spec in instance.travel.values() for matrix in (spec.time_min, spec.distance_m))
    return (*travel, *(leg.matrix for leg in instance.legs))


def _kind(change: Change) -> type:
    return type(change.record) if isinstance(change, Put) else change.kind


@dataclass(frozen=True)
class PluginView:
    """Вид, который получает плагин: только члены протокола View, план копией, хранилище и реестр закрыты."""

    _view: RuntimeView

    @cached_property
    def plan(self) -> Plan | None:
        """Копия плана вызова: правка плагина не доходит до хранилища и до других плагинов."""
        return copy.deepcopy(self._view.plan)

    def __getattr__(self, name: str) -> Any:
        """Член протокола View из вида базы; остальное AttributeError."""
        if name not in VIEW_MEMBERS:
            raise AttributeError(name)
        return getattr(self._view, name)


def run_query(query: Query, name: str, args: Mapping[str, Any], view: View) -> Any:
    """Аргументы и ответ по моделям Query, обоим сторонам копии JSON; отказ ValueError с query.args или query.answer."""
    given = TypeAdapter(query.args)
    try:
        checked = given.dump_python(given.validate_python(args), mode="json")
    except ValidationError:
        raise ValueError(message(KERNEL, "query.args", query=name)) from None
    answer = query.handler(checked, view)
    adapter = TypeAdapter(query.answer)
    try:
        return adapter.dump_python(adapter.validate_python(answer), mode="json")
    except ValidationError:
        raise ValueError(message(KERNEL, "query.answer", query=name)) from None


def render(template: str, params: Mapping[str, Param], lang: str = "ru") -> str:
    """Шаблон ICU: аргументы, минута как ЧЧ:ММ, списки, select и plural по CLDR языка lang; нет параметра: как есть."""
    parts, index = [], 0
    while (start := template.find("{", index)) >= 0:
        end = _closing(template, start)
        parts += [template[index:start], _placeholder(template[start + 1 : end], params, lang)]
        index = end + 1
    return "".join([*parts, template[index:]])


def _placeholder(body: str, params: Mapping[str, Param], lang: str) -> str:
    name, kind, options = (part.strip() for part in (*body.split(",", 2), "", "")[:3])
    if name not in params:
        return f"{{{body}}}"
    value = params[name]
    if kind in ("select", "plural"):
        branch = _branch(_branches(options), kind, value, lang)
        return render(branch.replace("#", str(value)) if kind == "plural" else branch, params, lang)
    if kind == "time":
        return f"{int(value) // 60:02d}:{int(value) % 60:02d}"
    if isinstance(value, (tuple, list)):
        return ", ".join(value)
    return str(value)


def _branch(branches: Mapping[str, str], kind: str, value: Param, lang: str) -> str:
    named = str(value) if kind == "select" else _plural(value, lang)
    return branches.get(f"={value}", branches.get(named, branches.get("other", "")))


def _plural(value: Param, lang: str) -> str:
    """Категория CLDR для числа: ru one, few, many, у дроби other; en one у 1, иначе other."""
    if not isinstance(value, int):
        return "other"
    if lang != "ru":
        return "one" if value == 1 else "other"
    last, tens = abs(value) % 10, abs(value) % 100
    if last == 1 and tens != 11:
        return "one"
    if 2 <= last <= 4 and not 12 <= tens <= 14:
        return "few"
    return "many"


def _branches(options: str) -> dict[str, str]:
    found, index = {}, 0
    while (start := options.find("{", index)) >= 0:
        end = _closing(options, start)
        found[options[index:start].strip()] = options[start + 1 : end]
        index = end + 1
    return found


def _closing(text: str, start: int) -> int:
    depth = 0
    for index in range(start, len(text)):
        depth += {"{": 1, "}": -1}.get(text[index], 0)
        if depth == 0:
            return index
    return len(text)


def with_arrivals(matrix: TravelMatrix, answers: Sequence[Sequence[Arrival]]) -> TravelMatrix:
    """Матрица с минутами отъезда из i и прибытия в j, где i != j и расстояние больше нуля."""
    size = len(matrix.time_min)
    arrive = [sum(arrivals[node].arrive_min for arrivals in answers) for node in range(size)]
    leave = [sum(arrivals[node].leave_min for arrivals in answers) for node in range(size)]
    time_min = tuple(
        tuple(
            minutes + (leave[i] + arrive[j] if i != j and matrix.distance_m[i][j] > 0 else 0)
            for j, minutes in enumerate(row)
        )
        for i, row in enumerate(matrix.time_min)
    )
    return TravelMatrix(time_min=time_min, distance_m=matrix.distance_m)


def open_view(
    runtime: Runtime, actor: Actor, day: DayState, params: VariantParams, plan: Plan | None = None
) -> RuntimeView:
    """Вид базы: реестр по params.plugins, settings и kernel из loader, now по часам, replanning по плану и дню."""
    registry = runtime.registry(params.plugins)
    return RuntimeView(
        registry=registry,
        store=runtime.store,
        actor=actor,
        day=day,
        params=params,
        settings=copy.deepcopy(dict(loader.plugin_settings(registry, params, KERNEL))),
        kernel=loader.kernel_settings(registry, params),
        now=runtime.clock(),
        base_url=runtime.base_url,
        plan=plan,
        replanning=replanning(plan.events if plan else (), day),
    )


def replanning(events: Sequence[object], day: DayState) -> bool:
    """Пересчёт: план или расчёт по событиям, или день уже начат и есть замороженные визиты."""
    return bool(events) or any(engineer.done for engineer in day.engineers.values())
