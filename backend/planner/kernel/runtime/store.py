"""Хранилище (Б3): записи дня по (вид, id) и записи global, журнал, слой плана, два расписания, состояние дня, диск."""

from __future__ import annotations

import copy
import itertools
import json
import math
import os
import threading
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, fields, replace
from functools import cache, wraps
from pathlib import Path
from types import MappingProxyType
from typing import Any, Concatenate, ParamSpec, Protocol, TypeVar

from pydantic import TypeAdapter

from planner.kernel import KERNEL
from planner.kernel.api import FILE_NAME
from planner.kernel.changes import Actor, Change, Committed, Delete, Entry, Put
from planner.kernel.evaluation import Evaluation
from planner.kernel.messages import message
from planner.kernel.records import (
    ARRIVED,
    DEPARTED,
    FINISHED,
    INTERRUPTED,
    RECORD_KINDS,
    SCHEMA_VERSION,
    STARTED,
    Day,
    DayState,
    Engineer,
    EngineerState,
    Migration,
    Order,
    Point,
    PositionFact,
    RecordType,
    Route,
    StatusFact,
    Visit,
)

R = TypeVar("R")
P = ParamSpec("P")

BASE_MIGRATIONS: Mapping[str, Mapping[int, Migration]] = MappingProxyType({})
EARTH_RADIUS_M = 6_371_000
STAGES = (DEPARTED, ARRIVED, STARTED, FINISHED)


class Records(Protocol):
    """Записи только для чтения: дня, global и слоёв плана с его предками; ключ это вид записи и id."""

    def get(self, kind: type[R], id: str) -> R | None: ...

    def all(self, kind: type[R]) -> Iterable[R]: ...


class Store(Protocol):
    """Все дни и записи global; меняет записи только apply, одной записью журнала дня на вызов."""

    def days(self) -> tuple[Day, ...]:
        """Дни по дате; день создаёт apply с Put(Day) под новым day_id."""

    def records(
        self, day_id: str, plan_id: str | None = None, basis: int | None = None, changes: Sequence[Change] = ()
    ) -> Records:
        """Записи дня на запись журнала basis (None последняя), слои плана и предков, черновые changes поверх."""

    def journal(self, day_id: str, since: int = 0) -> tuple[Entry, ...]:
        """Записи журнала дня с seq больше since по возрастанию."""

    def apply(
        self,
        day_id: str,
        actor: Actor,
        action: str,
        changes: Sequence[Change],
        at: str,
        cause: int | None = None,
        request_id: str | None = None,
        digest: str | None = None,
        reverts: int | None = None,
    ) -> Entry:
        """Изменения разом с undo_of, digest и reverts в Entry; global в общее хранилище; store.kind, store.day."""

    def reply(self, request_id: str, actor: Actor | None = None) -> Committed | None:
        """Прежний итог команды по паре (actor, request_id); переживает перезапуск."""

    def remember(self, request_id: str, committed: Committed, actor: Actor | None = None) -> None:
        """Запомнить итог команды для повтора по паре (actor, request_id)."""

    def layer(self, plan_id: str) -> tuple[Change, ...]:
        """Слой плана: черновые изменения Outcome.changes, видные плану и его потомкам."""

    def set_layer(self, plan_id: str, changes: Sequence[Change]) -> None:
        """Записать или очистить слой плана; при выборе плана Б5 переносит слой в день через apply."""

    def cached(self, plan_id: str, version: int) -> Evaluation | None:
        """Сохранённое плановое расписание пары (план, версия); переживает перезапуск и смену источников."""

    def cache(self, plan_id: str, version: int, evaluation: Evaluation) -> None:
        """Сохранить оценку валидатора для пары (план, версия), на диск при save; уже сохранённую не заменяет."""

    def save(self) -> None:
        """Записать изменённые дни на диск с SCHEMA_VERSION и версиями видов."""

    def last_change(self, kind: type, id: str) -> tuple[str, int] | None:
        """День и seq последнего изменения записи global для проверки конфликта отмены; не global: None."""


def open_store(root: Path, record_types: Sequence[RecordType]) -> Store:
    """Хранилище из папки root с migrate; файл новее базы kernel.store.version, вид без типа хранится сырым."""
    store = _FileStore(root, tuple(record_types))
    store.load()
    return store


def migrate(data: Mapping[str, Any], version: int, target: int, migrations: Mapping[int, Migration]) -> dict[str, Any]:
    """Запись с версии version до target по шагам n -> n+1; нет шага: ValueError(kernel.store.migration) (version)."""
    if version > target:
        raise ValueError(message(KERNEL, "store.version", version=version, max=target))
    result = copy.deepcopy(dict(data))
    for step in range(version, target):
        if step not in migrations:
            raise ValueError(message(KERNEL, "store.migration", version=step))
        result = migrations[step](result)
    return result


def kind_of(record: object, record_types: Sequence[RecordType]) -> str:
    """Вид записи по классу: RECORD_KINDS, затем RecordType плагинов; иначе ValueError(kernel.store.kind)."""
    return _kind_name(_kinds(record_types), type(record))


def undo_of(records: Records, changes: Sequence[Change]) -> tuple[Change, ...]:
    """Обратные изменения по записям до применения: прежняя запись Put, новой записи Delete, в обратном порядке."""
    return tuple(reversed([undo for change in changes for undo in _undo_one(records, change)]))


def _undo_one(records: Records, change: Change) -> tuple[Change, ...]:
    kind, id = (type(change.record), change.record.id) if isinstance(change, Put) else (change.kind, change.id)
    before = records.get(kind, id)
    if before is not None:
        return (Put(before),)
    return (Delete(kind, id),) if isinstance(change, Put) else ()


def _kinds(record_types: Sequence[RecordType]) -> dict[type, str]:
    return {record_type.cls: record_type.kind for record_type in record_types} | {
        cls: kind for kind, cls in RECORD_KINDS.items()
    }


def _kind_name(kinds: Mapping[type, str], cls: type) -> str:
    if cls not in kinds:
        raise ValueError(message(KERNEL, "store.kind", kind=cls.__name__))
    return kinds[cls]


Key = tuple[str, str]


@dataclass(frozen=True)
class _Raw:
    """Запись вида без типа: хранится как прочитана и пишется обратно без изменений."""

    kind: str
    id: str
    item: Mapping[str, Any]


@cache
def _adapter(cls: type) -> TypeAdapter[Any]:
    return TypeAdapter(cls)


def _check_day(day_id: str) -> str:
    if not FILE_NAME.fullmatch(day_id):
        raise ValueError(message(KERNEL, "store.day", day=day_id))
    return day_id


def _read_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if data["schema"] > SCHEMA_VERSION:
        raise ValueError(message(KERNEL, "store.version", version=data["schema"], max=SCHEMA_VERSION))
    return data


def _write_json(path: Path, data: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    with temporary.open("w", encoding="utf-8") as file:
        json.dump({"schema": SCHEMA_VERSION, **data}, file, ensure_ascii=False)
        file.flush()
        os.fsync(file.fileno())
    temporary.replace(path)


def _schedule_json(evaluation: Evaluation) -> dict[str, Any]:
    plain = replace(evaluation, routes=dict(evaluation.routes), cost=dict(evaluation.cost))
    return _adapter(Evaluation).dump_python(plain, mode="json")


def _locked(method: Callable[Concatenate[_FileStore, P], R]) -> Callable[Concatenate[_FileStore, P], R]:
    @wraps(method)
    def run(store: _FileStore, *args: P.args, **kwargs: P.kwargs) -> R:
        with store.lock:
            return method(store, *args, **kwargs)

    return run


class _Records:
    """Снимок записей по ключу (вид, id); классы переводятся в вид по таблице хранилища."""

    def __init__(self, state: Mapping[Key, Any], kinds: Mapping[type, str]) -> None:
        self._state = state
        self._kinds = kinds

    def get(self, kind: type[R], id: str) -> R | None:
        return self._state.get((self._kinds.get(kind, ""), id))

    def all(self, kind: type[R]) -> tuple[R, ...]:
        name = self._kinds.get(kind, "")
        return tuple(record for (record_kind, _), record in self._state.items() if record_kind == name)


class _FileStore:
    """Хранилище в памяти с записью в папку root."""

    def __init__(self, root: Path, record_types: tuple[RecordType, ...]) -> None:
        self._root = root
        self._kinds = _kinds(record_types)
        self._classes = {kind: cls for cls, kind in self._kinds.items()}
        self._versions = {kind: SCHEMA_VERSION for kind in RECORD_KINDS} | {t.kind: t.version for t in record_types}
        self._migrations = {kind: BASE_MIGRATIONS.get(kind, {}) for kind in RECORD_KINDS} | {
            t.kind: t.migrations for t in record_types
        }
        self._global_kinds = {record_type.kind for record_type in record_types if record_type.scope == "global"}
        self._days: dict[str, dict[Key, Any]] = {}
        self._global: dict[Key, Any] = {}
        self._journals: dict[str, list[Entry]] = {}
        self._last: dict[Key, tuple[str, int]] = {}
        self._layers: dict[str, tuple[Change, ...]] = {}
        self._replies: dict[tuple[Actor | None, str], Committed] = {}
        self._cache: dict[tuple[str, int], Evaluation] = {}
        self._stored_journals: dict[str, list[dict[str, Any]]] = {}
        self._stored_layers: dict[str, list[dict[str, Any]]] = {}
        self._dirty: set[str | None] = set()
        self.lock = threading.RLock()

    def load(self) -> None:
        """Прочитать store.json и days/*.json из root с миграцией записей."""
        head = _read_json(self._root / "store.json") or {}
        self._global = self._decode_state(head.get("records", ()))
        self._last = {(item["kind"], item["id"]): (item["day"], item["seq"]) for item in head.get("last", ())}
        self._stored_layers = dict(head.get("layers", {}))
        self._layers = {plan_id: self._decode_changes(items) for plan_id, items in self._stored_layers.items()}
        self._cache = {
            (item["plan"], item["version"]): _adapter(Evaluation).validate_python(item["evaluation"])
            for item in head.get("schedules", ())
        }
        self._replies = {
            (Actor(**item["actor"]) if item["actor"] else None, item["request_id"]): Committed(**item["committed"])
            for item in head.get("replies", ())
        }
        for path in sorted((self._root / "days").glob("*.json")):
            data = _read_json(path) or {}
            day_id = _check_day(data["day"])
            self._days[day_id] = self._decode_state(data["records"])
            self._stored_journals[day_id] = list(data["journal"])
            self._journals[day_id] = [self._decode_entry(item) for item in data["journal"]]

    @_locked
    def save(self) -> None:
        for day_id in sorted(self._dirty - {None}, key=str):
            _write_json(self._root / "days" / f"{day_id}.json", self._day_file(day_id))
        if None in self._dirty:
            _write_json(self._root / "store.json", self._head_file())
        self._dirty.clear()

    def _day_file(self, day_id: str) -> dict[str, Any]:
        records = self._encode_state(self._days.get(day_id, {}))
        return {"day": day_id, "records": records, "journal": self._stored_journals.get(day_id, [])}

    def _head_file(self) -> dict[str, Any]:
        replies = [
            {
                "actor": asdict(actor) if actor else None,
                "request_id": request_id,
                "committed": committed.model_dump(mode="json"),
            }
            for (actor, request_id), committed in self._replies.items()
        ]
        last = [{"kind": kind, "id": key, "day": day, "seq": seq} for (kind, key), (day, seq) in self._last.items()]
        records = self._encode_state(self._global)
        schedules = [
            {"plan": plan_id, "version": version, "evaluation": _schedule_json(item)}
            for (plan_id, version), item in self._cache.items()
        ]
        head = {"records": records, "last": last, "layers": self._stored_layers, "replies": replies}
        return head | {"schedules": schedules}

    def _encode(self, record: Any) -> dict[str, Any]:
        if isinstance(record, _Raw):
            return dict(record.item)
        kind = _kind_name(self._kinds, type(record))
        data = _adapter(type(record)).dump_python(record, mode="json")
        return {"kind": kind, "version": self._versions[kind], "id": record.id, "data": data}

    def _decode(self, item: Mapping[str, Any]) -> Any:
        kind = item["kind"]
        if kind not in self._classes:
            return _Raw(kind, item["id"], item)
        data = migrate(item["data"], item["version"], self._versions[kind], self._migrations[kind])
        return _adapter(self._classes[kind]).validate_python(data)

    def _encode_state(self, state: Mapping[Key, Any]) -> list[dict[str, Any]]:
        return [self._encode(record) for record in state.values()]

    def _decode_state(self, items: Iterable[Mapping[str, Any]]) -> dict[Key, Any]:
        return {(item["kind"], item["id"]): self._decode(item) for item in items}

    def _encode_changes(self, changes: Sequence[Change]) -> list[dict[str, Any]]:
        return [
            {"put": self._encode(change.record)} if isinstance(change, Put)
            else {"delete": _kind_name(self._kinds, change.kind), "id": change.id}
            for change in changes
        ]

    def _decode_changes(self, items: Iterable[Mapping[str, Any]]) -> tuple[Change, ...]:
        decoded: list[Change] = []
        for item in items:
            if "put" in item and item["put"]["kind"] in self._classes:
                decoded.append(Put(self._decode(item["put"])))
            elif item.get("delete") in self._classes:
                decoded.append(Delete(self._classes[item["delete"]], item["id"]))
        return tuple(decoded)

    def _encode_entry(self, entry: Entry) -> dict[str, Any]:
        plain = {field.name: getattr(entry, field.name) for field in fields(Entry)}
        return plain | {
            "actor": asdict(entry.actor),
            "changes": self._encode_changes(entry.changes),
            "undo": self._encode_changes(entry.undo),
        }

    def _decode_entry(self, item: Mapping[str, Any]) -> Entry:
        return Entry(**{
            **item,
            "actor": Actor(**item["actor"]),
            "changes": self._decode_changes(item["changes"]),
            "undo": self._decode_changes(item["undo"]),
        })

    def _key(self, change: Change) -> Key:
        if isinstance(change, Put):
            return _kind_name(self._kinds, type(change.record)), change.record.id
        return _kind_name(self._kinds, change.kind), change.id

    @_locked
    def days(self) -> tuple[Day, ...]:
        found = [record for day in self._days.values() for (kind, _), record in day.items() if kind == "day"]
        return tuple(sorted(found, key=lambda day: (day.date, day.id)))

    @_locked
    def records(
        self, day_id: str, plan_id: str | None = None, basis: int | None = None, changes: Sequence[Change] = ()
    ) -> Records:
        state = self._global | self._days.get(day_id, {})
        later = [entry for entry in reversed(self._journals.get(day_id, ())) if basis is not None and entry.seq > basis]
        drafts = [change for plan in self._lineage(state, plan_id) for change in self._layers.get(plan, ())]
        for change in [undo for entry in later for undo in entry.undo] + drafts + list(changes):
            key = self._key(change)
            if isinstance(change, Put):
                state[key] = change.record
            else:
                state.pop(key, None)
        return _Records(state, self._kinds)

    def _lineage(self, state: Mapping[Key, Any], plan_id: str | None) -> list[str]:
        chain: list[str] = []
        while plan_id is not None and plan_id not in chain:
            chain.insert(0, plan_id)
            plan = state.get(("plan", plan_id))
            plan_id = plan.parent_id if plan else None
        return chain

    def reply(self, request_id: str, actor: Actor | None = None) -> Committed | None:
        return self._replies.get((actor, request_id))

    @_locked
    def remember(self, request_id: str, committed: Committed, actor: Actor | None = None) -> None:
        self._replies[(actor, request_id)] = committed
        self._dirty.add(None)

    def cached(self, plan_id: str, version: int) -> Evaluation | None:
        return self._cache.get((plan_id, version))

    @_locked
    def cache(self, plan_id: str, version: int, evaluation: Evaluation) -> None:
        if (plan_id, version) in self._cache:
            return
        self._cache[(plan_id, version)] = evaluation
        self._dirty.add(None)

    def layer(self, plan_id: str) -> tuple[Change, ...]:
        return self._layers.get(plan_id, ())

    @_locked
    def set_layer(self, plan_id: str, changes: Sequence[Change]) -> None:
        self._stored_layers[plan_id] = self._encode_changes(changes)
        self._layers[plan_id] = tuple(changes)
        self._dirty.add(None)

    @_locked
    def journal(self, day_id: str, since: int = 0) -> tuple[Entry, ...]:
        return tuple(entry for entry in self._journals.get(day_id, ()) if entry.seq > since)

    @_locked
    def apply(
        self,
        day_id: str,
        actor: Actor,
        action: str,
        changes: Sequence[Change],
        at: str,
        cause: int | None = None,
        request_id: str | None = None,
        digest: str | None = None,
        reverts: int | None = None,
    ) -> Entry:
        _check_day(day_id)
        keys = [self._key(change) for change in changes]
        journal = self._journals.setdefault(day_id, [])
        entry = Entry(
            seq=len(journal) + 1,
            day_id=day_id,
            actor=actor,
            action=action,
            changes=tuple(changes),
            undo=undo_of(self.records(day_id), changes),
            at=at,
            cause=cause,
            request_id=request_id,
            digest=digest,
            reverts=reverts,
        )
        for key, change in zip(keys, changes, strict=True):
            self._write(day_id, entry.seq, key, change)
        journal.append(entry)
        self._stored_journals.setdefault(day_id, []).append(self._encode_entry(entry))
        self._dirty.add(day_id)
        return entry

    def last_change(self, kind: type, id: str) -> tuple[str, int] | None:
        return self._last.get((self._kinds.get(kind, ""), id))

    def _write(self, day_id: str, seq: int, key: Key, change: Change) -> None:
        state = self._days.setdefault(day_id, {})
        if key[0] in self._global_kinds:
            state = self._global
            self._last[key] = (day_id, seq)
            self._dirty.add(None)
        if isinstance(change, Put):
            state[key] = change.record
        else:
            state.pop(key, None)


def actual_routes(records: Records, until_s: int) -> Mapping[str, Route]:
    """Фактическое расписание из StatusFact и PositionFact дня до секунды until_s, той же формы, что плановое."""
    statuses = sorted((fact for fact in records.all(StatusFact) if fact.at_s <= until_s), key=lambda fact: fact.at_s)
    positions = sorted((fact for fact in records.all(PositionFact) if fact.at_s <= until_s), key=lambda fact: fact.at_s)
    engineers = sorted({fact.engineer_id for fact in statuses} | {fact.engineer_id for fact in positions})
    return MappingProxyType({
        engineer_id: _actual_route(
            engineer_id,
            [fact for fact in statuses if fact.engineer_id == engineer_id],
            [fact for fact in positions if fact.engineer_id == engineer_id],
        )
        for engineer_id in engineers
    })


def _actual_route(engineer_id: str, statuses: list[StatusFact], positions: list[PositionFact]) -> Route:
    visits = tuple(_actual_visit(attempt, positions) for attempt in _attempts(statuses))
    return Route(
        engineer_id=engineer_id,
        visits=visits,
        end=visits[-1].finish if visits else 0,
        distance_m=_distance_m([fact.point for fact in positions]),
        travel_min=sum(visit.travel_min for visit in visits),
        work_min=sum(visit.finish - visit.start for visit in visits),
        wait_min=sum(visit.start - visit.arrive for visit in visits),
    )


def _attempts(statuses: list[StatusFact]) -> list[list[StatusFact]]:
    running: dict[str, list[StatusFact]] = {}
    closed: list[list[StatusFact]] = []
    for fact in statuses:
        running.setdefault(fact.order_id, []).append(fact)
        if fact.status in (FINISHED, INTERRUPTED):
            closed.append(running.pop(fact.order_id))
    return sorted(closed + list(running.values()), key=lambda attempt: attempt[0].at_s)


def _actual_visit(attempt: list[StatusFact], positions: list[PositionFact]) -> Visit:
    depart, arrive, start, finish = _stage_seconds(attempt)
    return Visit(
        order_id=attempt[0].order_id,
        depart=depart // 60,
        arrive=arrive // 60,
        start=start // 60,
        finish=finish // 60,
        travel_min=arrive // 60 - depart // 60,
        travel_m=_distance_m([fact.point for fact in positions if depart <= fact.at_s <= arrive]),
        frozen=attempt[-1].status != INTERRUPTED,
    )


def _stage_seconds(attempt: list[StatusFact]) -> list[int]:
    seconds = {fact.status: fact.at_s for fact in attempt}
    known = [index for index, status in enumerate(STAGES) if status in seconds]
    times: list[int] = []
    for index, status in enumerate(STAGES):
        if status in seconds:
            times.append(seconds[status])
        elif known and index < known[-1]:
            times.append(times[-1] if times else attempt[0].at_s)
        else:
            times.append(attempt[-1].at_s)
    return times


def _distance_m(points: Sequence[Point]) -> int:
    return round(sum(_haversine_m(a, b) for a, b in itertools.pairwise(points)))


def _haversine_m(a: Point, b: Point) -> float:
    lat_a, lat_b = math.radians(a.lat), math.radians(b.lat)
    half = math.sin((lat_b - lat_a) / 2) ** 2
    half += math.cos(lat_a) * math.cos(lat_b) * math.sin(math.radians(b.lon - a.lon) / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(half))


def day_state(records: Records, planned: Mapping[str, Route], at_s: int, basis: int) -> DayState:
    """Состояние по визитам в at_s: факты, иначе planned, заморозка, начатый перерыв и положение; pool без заморозки."""
    actual = actual_routes(records, at_s)
    orders = {order.id: order for order in records.all(Order)}
    statuses = sorted((fact for fact in records.all(StatusFact) if fact.at_s <= at_s), key=lambda fact: fact.at_s)
    latest = {(fact.engineer_id, fact.order_id): fact.status for fact in statuses if fact.status in STAGES}
    marks = sorted((fact for fact in records.all(PositionFact) if fact.at_s <= at_s), key=lambda fact: fact.at_s)
    engineers: dict[str, EngineerState] = {}
    for engineer in records.all(Engineer):
        own = actual.get(engineer.id, Route(engineer.id))
        plan = planned.get(engineer.id, Route(engineer.id))
        reached = {order: STAGES.index(status) for (whose, order), status in latest.items() if whose == engineer.id}
        done = _frozen_visits(own, plan, reached, at_s)
        mark = next((fact for fact in reversed(marks) if fact.engineer_id == engineer.id), None)
        engineers[engineer.id] = EngineerState(
            engineer_id=engineer.id,
            free_at=max([at_s // 60] + [visit.finish for visit in done]),
            position=_position(done, mark, orders),
            done=done,
            load_min=sum(visit.travel_min + visit.finish - visit.start for visit in done),
            distance_m=sum(visit.travel_m for visit in done),
            break_span=plan.break_span if plan.break_span and plan.break_span[0] * 60 <= at_s else None,
        )
    frozen = {visit.order_id for state in engineers.values() for visit in state.done}
    day = next(iter(records.all(Day)), None)
    return DayState(
        day_id=day.id if day else "",
        at=at_s // 60,
        basis=basis,
        pool=tuple(sorted(order_id for order_id in orders if order_id not in frozen)),
        engineers=MappingProxyType(engineers),
        at_s=at_s,
    )


def _frozen_visits(actual: Route, planned: Route, reached: Mapping[str, int], at_s: int) -> tuple[Visit, ...]:
    with_facts = {visit.order_id for visit in actual.visits}
    plan = {visit.order_id: visit for visit in planned.visits}
    from_facts = [
        _rest_from_plan(visit, plan[visit.order_id], reached[visit.order_id]) if visit.order_id in plan else visit
        for visit in actual.visits
        if visit.frozen
    ]
    from_plan = [
        replace(visit, frozen=True)
        for visit in planned.visits
        if visit.order_id not in with_facts and visit.depart * 60 <= at_s
    ]
    return tuple(sorted(from_facts + from_plan, key=lambda visit: (visit.depart, visit.finish)))


def _rest_from_plan(visit: Visit, planned: Visit, reached: int) -> Visit:
    """Визит в работе: этапы после последнего факта из планового визита, но не раньше этого факта."""
    times = (visit.depart, visit.arrive, visit.start, visit.finish)
    plan = (planned.depart, planned.arrive, planned.start, planned.finish)
    _, arrive, start, finish = (
        time if index <= reached else max(plan[index], times[reached]) for index, time in enumerate(times)
    )
    return replace(visit, arrive=arrive, start=start, finish=finish, travel_min=arrive - visit.depart)


def _position(done: tuple[Visit, ...], mark: PositionFact | None, orders: Mapping[str, Order]) -> Point | None:
    end_s = done[-1].finish * 60 if done else -1
    if mark is not None and mark.at_s > end_s:
        return mark.point
    order = orders.get(done[-1].order_id) if done else None
    return order.point if order else None
