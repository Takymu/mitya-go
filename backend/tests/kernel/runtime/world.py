"""Мир в памяти для тестов Б5b: хранилище по протоколу Store, реестр руками, заглушки швов Б2-Б6."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field, replace
from typing import Any

from planner.kernel.api import Moment
from planner.kernel.changes import Actor, Block, Change, Committed, Delete, Entry, Put
from planner.kernel.evaluation import Evaluation, Violation
from planner.kernel.manifest import Manifest, PluginStatus
from planner.kernel.messages import Message
from planner.kernel.records import Day, DayState, Plan, RecordType
from planner.kernel.runtime import commands, http
from planner.kernel.runtime.loader import Contribution, Registry
from planner.kernel.runtime.view import Runtime, RuntimeView
from planner.kernel.settings import KernelSettings, Layer, VariantParams

DAY = Day(id="d1", date="2026-10-19")
CLOCK = "2026-10-19T08:00:00+03:00"
PARAMS = VariantParams(plugins=("edit",))
PLAN = Plan(id="p1", day_id="d1", version=1, routes={"e1": ("o1", "o2")}, params=PARAMS)
DISPATCHER = Actor(kind="session", id="s1")
OTHER = Actor(kind="session", id="s2")


def key_of(change: Change) -> tuple[type, str]:
    """Ключ изменения в хранилище."""
    return (type(change.record), change.record.id) if isinstance(change, Put) else (change.kind, change.id)


@dataclass(frozen=True)
class MemoryRecords:
    """Записи дня и global в памяти."""

    items: dict[tuple[type, str], Any]

    def get(self, kind: type, id: str) -> Any:
        return self.items.get((kind, id))

    def all(self, kind: type) -> tuple[Any, ...]:
        return tuple(record for (cls, _), record in self.items.items() if cls is kind)


@dataclass
class MemoryStore:
    """Store в памяти: записи по дням, общие записи global по классу, журнал и итоги повторов."""

    day_list: tuple[Day, ...] = (DAY,)
    global_kinds: tuple[type, ...] = ()
    items: dict[str, dict[tuple[type, str], Any]] = field(default_factory=dict)
    shared: dict[tuple[type, str], Any] = field(default_factory=dict)
    entries: dict[str, list[Entry]] = field(default_factory=dict)
    replies: dict[tuple[Actor | None, str], Committed] = field(default_factory=dict)
    changed: dict[tuple[type, str], tuple[str, int]] = field(default_factory=dict)
    schedules: dict[tuple[str, int], Evaluation] = field(default_factory=dict)
    layers: dict[str, tuple[Change, ...]] = field(default_factory=dict)
    saved: int = 0
    lock: Any = field(default_factory=threading.RLock, init=False, repr=False, compare=False)

    def transaction(self):
        return self.lock

    def put(self, day_id: str, *records: Any) -> None:
        for record in records:
            self._place(day_id, (type(record), record.id))[(type(record), record.id)] = record

    def days(self) -> tuple[Day, ...]:
        return self.day_list

    def records(self, day_id: str, plan_id: str | None = None, basis: int | None = None, changes=()) -> MemoryRecords:
        items = {**self.items.get(day_id, {}), **self.shared}
        undo = () if basis is None else tuple(
            change for entry in reversed(self.journal(day_id, basis)) for change in entry.undo
        )
        layer = self.layer(plan_id) if plan_id else ()
        for change in (*undo, *layer, *changes):
            if isinstance(change, Put):
                items[key_of(change)] = change.record
            else:
                items.pop(key_of(change), None)
        return MemoryRecords(items)

    def journal(self, day_id: str, since: int = 0) -> tuple[Entry, ...]:
        return tuple(entry for entry in self.entries.get(day_id, []) if entry.seq > since)

    def last_seq(self, day_id: str) -> int:
        return len(self.entries.get(day_id, []))

    def apply(self, day_id, actor, action, changes, at, cause=None, request_id=None, digest=None, reverts=None, layers=None):
        added = tuple(change.record for change in changes if isinstance(change, Put) and isinstance(change.record, Day))
        gone = {change.id for change in changes if isinstance(change, Delete) and change.kind is Day}
        self.day_list = tuple({day.id: day for day in self.day_list + added if day.id not in gone}.values())
        undo = []
        for change in changes:
            key = key_of(change)
            place = self._place(day_id, key)
            undo.append(Put(place[key]) if key in place else Delete(key[0], key[1]))
            if isinstance(change, Put):
                place[key] = change.record
            else:
                place.pop(key, None)
        journal = self.entries.setdefault(day_id, [])
        entry = Entry(
            seq=len(journal) + 1,
            day_id=day_id,
            actor=actor,
            action=action,
            changes=tuple(changes),
            undo=tuple(reversed(undo)),
            at=at,
            cause=cause,
            request_id=request_id,
            digest=digest,
            reverts=reverts,
            layers=dict(layers or {}),
        )
        journal.append(entry)
        self.changed |= {key_of(change): (day_id, entry.seq) for change in changes if key_of(change)[0] in self.global_kinds}
        return entry

    def reply(self, request_id: str, actor: Actor | None = None) -> Committed | None:
        return self.replies.get((actor, request_id))

    def remember(self, request_id: str, committed: Committed, actor: Actor | None = None) -> None:
        self.replies[(actor, request_id)] = committed

    def last_change(self, kind: type, id: str) -> tuple[str, int] | None:
        return self.changed.get((kind, id))

    def save(self) -> None:
        self.saved += 1

    def cache(self, plan_id: str, version: int, evaluation: Evaluation) -> None:
        self.schedules[(plan_id, version)] = evaluation

    def cached(self, plan_id: str, version: int) -> Evaluation | None:
        return self.schedules.get((plan_id, version))

    def layer(self, plan_id: str) -> tuple[Change, ...]:
        return self.layers.get(plan_id, ())

    def set_layer(self, plan_id: str, changes: tuple[Change, ...]) -> None:
        self.layers[plan_id] = tuple(changes)

    def _place(self, day_id: str, key: tuple[type, str]) -> dict:
        return self.shared if key[0] in self.global_kinds else self.items.setdefault(day_id, {})


def contribution(point: str, name: str, value: Any) -> Contribution:
    """Вклад `<plugin-id>.<key>` в точку или хук."""
    plugin_id, _, key = name.partition(".")
    return Contribution(plugin_id=plugin_id, point=point, key=key, name=name, value=value)


@dataclass
class World:
    """Хранилище, вклады и ответы заглушек, которые тест меняет до вызова."""

    store: MemoryStore = field(default_factory=MemoryStore)
    points: dict[str, list[Contribution]] = field(default_factory=dict)
    hooks: dict[str, list[Contribution]] = field(default_factory=dict)
    record_types: list[RecordType] = field(default_factory=list)
    violations: list[Violation] = field(default_factory=list)
    foreign: list[Message] = field(default_factory=list)
    states: list[int] = field(default_factory=list)
    evaluated: list[Any] = field(default_factory=list)
    clock: str = CLOCK
    dictionaries: dict[str, dict[str, dict[str, str]]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.store.put(DAY.id, PLAN)

    def command(self, name: str, handler: Any) -> None:
        self.points.setdefault("commands", []).append(contribution("commands", name, handler))

    def add(self, point: str, name: str, value: Any) -> None:
        self.points.setdefault(point, []).append(contribution(point, name, value))

    def hook(self, hook: str, plugin_id: str, handler: Any) -> None:
        self.hooks.setdefault(hook, []).append(contribution(hook, f"{plugin_id}.{hook}", handler))

    @property
    def runtime(self) -> Runtime:
        return Runtime(
            store=self.store,
            registry=self.registry,
            deployer=Layer(name="deployer", plugins=("edit",)),
            clock=lambda: self.clock,
        )

    def registry(self, plugins: tuple[str, ...]) -> Registry:
        manifest = Manifest(id="edit", version="1.0.0", contract="1.0")
        return Registry(
            plugins=plugins,
            statuses={"edit": PluginStatus(manifest=manifest, enabled=True)},
            points={point: tuple(items) for point, items in self.points.items()},
            hooks={hook: tuple(items) for hook, items in self.hooks.items()},
            capabilities={},
            supports={},
            models={},
            settings={},
        )

    def view(self) -> RuntimeView:
        state = DayState(day_id=DAY.id, at=0, basis=0, pool=(), engineers={}, at_s=0)
        return _open_view(self.runtime, DISPATCHER, state, PARAMS)

    def plan(self) -> Plan:
        return self.store.records(DAY.id).get(Plan, PLAN.id)

    def patch(self, monkeypatch) -> World:
        monkeypatch.setattr(Registry, "at", _at)
        monkeypatch.setattr(Registry, "named", _named)
        monkeypatch.setattr(Registry, "provider", lambda registry, capability: None)
        monkeypatch.setattr(Registry, "record_types", lambda registry: tuple(self.record_types))
        monkeypatch.setattr(RuntimeView, "scoped", lambda view, plugin_id: replace(view, plugin_id=plugin_id))
        monkeypatch.setattr(RuntimeView, "report", lambda view, fraction, note=None: view.on_report(fraction, note))
        monkeypatch.setattr(RuntimeView, "evaluate", lambda view, *args: self._evaluate(view, *args))
        monkeypatch.setattr(commands, "open_view", _open_view)
        monkeypatch.setattr(commands, "state_at", self._state_at)
        monkeypatch.setattr(commands, "run_hooks", _run_hooks)
        monkeypatch.setattr(
            commands, "foreign_changes", lambda registry, plugin_id, changes, records: tuple(self.foreign)
        )
        monkeypatch.setattr(commands, "first", _first)
        monkeypatch.setattr(http, "open_view", _open_view)
        monkeypatch.setattr(http, "dictionaries", lambda registry, lang: self.dictionaries.get(lang, {}))
        return self

    def _state_at(self, runtime: Runtime, day_id: str, at_s: int, changes=(), plan_id=None) -> DayState:
        self.states.append(at_s)
        basis = len(self.store.entries.get(day_id, []))
        return DayState(day_id=day_id, at=at_s // 60, basis=basis, pool=(), engineers={}, at_s=at_s)

    def _evaluate(self, view: RuntimeView, routes, changes=(), only=None) -> Evaluation:
        self.evaluated.append((dict(routes), tuple(changes), view.day.at_s))
        return Evaluation(routes={}, violations=tuple(self.violations))


def _at(registry: Registry, point: str, key: str | None = None) -> tuple[Contribution, ...]:
    return tuple(item for item in registry.points.get(point, ()) if key in (None, item.key))


def _named(registry: Registry, point: str, name: str) -> Contribution | None:
    return next((item for item in registry.points.get(point, ()) if item.name == name), None)


def _first(registry: Registry, point: str, scope, ask, key: str | None = None):
    answers = (ask(item.value, scope(item.plugin_id)) for item in _at(registry, point, key))
    return next((answer for answer in answers if answer is not None), None)


def _open_view(runtime: Runtime, actor: Actor, day: DayState, params: VariantParams, plan: Plan | None = None):
    return RuntimeView(
        registry=runtime.registry(params.plugins),
        store=runtime.store,
        actor=actor,
        day=day,
        params=params,
        settings={},
        kernel=KernelSettings(),
        now=runtime.clock(),
        plan=plan,
    )


def _run_hooks(view: RuntimeView, hook: str, moment: Moment):
    groups = []
    for item in view.registry.hooks.get(hook, ()):
        answer = item.value(moment, view.scoped(item.plugin_id))
        if isinstance(answer, Block):
            return answer
        if answer:
            groups.append((item.plugin_id, tuple(answer)))
    return tuple(groups)
