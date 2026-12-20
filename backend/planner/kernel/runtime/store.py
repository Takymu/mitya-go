"""Хранилище (Б3): записи дня по (вид, id) и записи global, журнал, слой плана, два расписания, состояние дня, диск."""

from __future__ import annotations

import bisect
import copy
import itertools
import json
import math
import os
import threading
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager, suppress
from dataclasses import asdict, dataclass, field, fields, replace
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
COMMIT_MARK = "commit.json"
JOURNAL_SUFFIX = ".journal.jsonl"
REPLIES_LOG = "replies.jsonl"
FACT_PREFIX = "fact."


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

    def last_seq(self, day_id: str) -> int:
        """Номер последней записи журнала дня, без дня ноль."""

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
        layers: Mapping[str, tuple[Change, ...]] | None = None,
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

    def transaction(self) -> AbstractContextManager[None]:
        """В одном потоке держать блокировку от чтения и изменений до save, включая откат при его ошибке."""

    def close(self) -> None:
        """Освободить папку для другого хранилища; несохранённые изменения не записываются, новые запрещены."""

    def last_change(self, kind: type, id: str) -> tuple[str, int] | None:
        """День и seq последнего изменения записи global для проверки конфликта отмены; не global: None."""


def open_store(root: Path, record_types: Sequence[RecordType]) -> Store:
    """Хранилище из папки root с migrate; файл новее базы kernel.store.version, вид без типа хранится сырым."""
    store = _FileStore(root, tuple(record_types))
    try:
        store.load()
    except BaseException:
        store.close()
        raise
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


def _temporary(path: Path) -> Path:
    return path.with_name(f".{path.name}.tmp")


def _sync_directory(path: Path) -> None:
    if os.name == "nt":
        # Windows does not expose directory descriptors. Files are flushed before replace.
        return
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _make_directory(path: Path) -> None:
    if path.exists():
        return
    _make_directory(path.parent)
    path.mkdir(exist_ok=True)
    _sync_directory(path.parent)


def _write_json(path: Path, data: Mapping[str, Any]) -> None:
    _make_directory(path.parent)
    with path.open("w", encoding="utf-8") as file:
        json.dump({"schema": SCHEMA_VERSION, **data}, file, ensure_ascii=False)
        file.flush()
        os.fsync(file.fileno())
    _sync_directory(path.parent)


def _append_jsonl(path: Path, items: Sequence[Mapping[str, Any]]) -> None:
    _make_directory(path.parent)
    created = not path.exists()
    with path.open("a", encoding="utf-8") as file:
        for item in items:
            file.write(json.dumps(item, ensure_ascii=False))
            file.write("\n")
        file.flush()
        os.fsync(file.fileno())
    if created:
        _sync_directory(path.parent)


def _restorer(mapping: dict[Any, Any], key: Any) -> Callable[[], None]:
    """Шаг отмены: mapping[key] снова нынешний или снова без ключа."""
    if key in mapping:
        value = mapping[key]
        return lambda: mapping.__setitem__(key, value)
    return lambda: mapping.pop(key, None)


@dataclass(frozen=True, eq=False)
class _Pending:
    """Изменение памяти, которого ещё нет на диске: файлы, шаги отмены, запись-причина, своя запись журнала, поток."""

    files: frozenset[str | None]
    undo: list[Callable[[], None]]
    cause: tuple[str, int] | None = None
    entry: tuple[str, int] | None = None
    thread: int = field(default_factory=threading.get_ident)


def _schedule_json(evaluation: Evaluation) -> dict[str, Any]:
    plain = replace(evaluation, routes=dict(evaluation.routes), cost=dict(evaluation.cost))
    return _adapter(Evaluation).dump_python(plain, mode="json")


def _locked(method: Callable[Concatenate[_FileStore, P], R]) -> Callable[Concatenate[_FileStore, P], R]:
    @wraps(method)
    def run(store: _FileStore, *args: P.args, **kwargs: P.kwargs) -> R:
        with store.lock:
            return method(store, *args, **kwargs)

    return run


def _writable(method: Callable[Concatenate[_FileStore, P], R]) -> Callable[Concatenate[_FileStore, P], R]:
    @wraps(method)
    def run(store: _FileStore, *args: P.args, **kwargs: P.kwargs) -> R:
        with store.transaction():
            return method(store, *args, **kwargs)

    return run


class _Merged:
    """Записи global и дня без копирования: ключ дня важнее, виды у них не пересекаются."""

    def __init__(self, global_state: Mapping[Key, Any], day_state: Mapping[Key, Any]) -> None:
        self._global = global_state
        self._day = day_state

    def __getitem__(self, key: Key) -> Any:
        return self._day[key] if key in self._day else self._global[key]

    def __iter__(self):
        yield from self._global
        yield from self._day

    def __len__(self) -> int:
        return len(self._global) + len(self._day)

    def items(self):
        return itertools.chain(self._global.items(), self._day.items())

    def get(self, key: Key, default: Any = None) -> Any:
        return self._day.get(key, self._global.get(key, default))


class _Records:
    """Снимок записей по ключу (вид, id); классы переводятся в вид по таблице хранилища."""

    def __init__(
        self,
        state: Mapping[Key, Any],
        kinds: Mapping[type, str],
        index: _DayIndex | None = None,
        catalog: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> None:
        self._state = state
        self._kinds = kinds
        self.index = index
        self._catalog = catalog

    def get(self, kind: type[R], id: str) -> R | None:
        return self._state.get((self._kinds.get(kind, ""), id))

    def all(self, kind: type[R]) -> tuple[R, ...]:
        name = self._kinds.get(kind, "")
        if self._catalog is not None and not name.startswith(FACT_PREFIX):
            return tuple(self._catalog.get(name, {}).values())
        return tuple(record for (record_kind, _), record in self._state.items() if record_kind == name)


class _DayIndex:
    """Факты дня по инженерам в порядке at_s и посчитанные по ним маршруты до секунды."""

    def __init__(self) -> None:
        self.positions: dict[str, dict[str, dict[str, PositionFact]]] = {}
        self.ordered_positions: dict[tuple[str, str], list[PositionFact]] = {}
        self.position_distances: dict[tuple[str, str], list[float]] = {}
        self.statuses: dict[str, list[StatusFact]] = {}
        self.revisions: dict[str, int] = {}
        self.status_revisions: dict[str, int] = {}
        self.routes: dict[str, tuple[int, int, Route]] = {}
        self.attempts: dict[str, tuple[int, list[list[StatusFact]]]] = {}
        self.latest: dict[str, tuple[int, int, int, dict[str, str]]] = {}

    @classmethod
    def of(cls, state: Mapping[Key, Any]) -> _DayIndex:
        index = cls()
        for record in state.values():
            if isinstance(record, (PositionFact, StatusFact)):
                index.add(record)
        for engineer_id in index.positions:
            index.tracks(engineer_id)
        return index

    def add(self, record: PositionFact | StatusFact) -> None:
        if isinstance(record, PositionFact):
            found = self.positions.setdefault(record.engineer_id, {}).setdefault(record.carrier, {})
            found[record.id] = record
            key = (record.engineer_id, record.carrier)
            ordered = self.ordered_positions.get(key)
            if ordered and record.at_s > ordered[-1].at_s:
                distances = self.position_distances[key]
                distances.append(distances[-1] + _haversine_m(ordered[-1].point, record.point))
                ordered.append(record)
            else:
                self.ordered_positions.pop(key, None)
            self._changed(record.engineer_id, False)
            return
        found = self.statuses.setdefault(record.engineer_id, [])
        place = bisect.bisect_right(found, (record.at_s, record.id), key=lambda fact: (fact.at_s, fact.id))
        found.insert(place, record)
        self._changed(record.engineer_id, True)

    def remove(self, record: PositionFact | StatusFact) -> None:
        if isinstance(record, PositionFact):
            found = self.positions.get(record.engineer_id, {}).get(record.carrier, {})
            found.pop(record.id, None)
            self.ordered_positions.pop((record.engineer_id, record.carrier), None)
            self._changed(record.engineer_id, False)
            return
        found = self.statuses.get(record.engineer_id, [])
        place = bisect.bisect_left(found, (record.at_s, record.id), key=lambda fact: (fact.at_s, fact.id))
        if place < len(found) and found[place].id == record.id:
            found.pop(place)
        self._changed(record.engineer_id, True)

    def tracks(self, engineer_id: str) -> dict[str, list[PositionFact]]:
        found = {}
        for carrier, facts in self.positions.get(engineer_id, {}).items():
            key = (engineer_id, carrier)
            if key not in self.ordered_positions:
                positions = sorted(facts.values(), key=lambda fact: (fact.at_s, fact.id))
                self.ordered_positions[key] = positions
                distances = [0.0] if positions else []
                for previous, current in itertools.pairwise(positions):
                    distances.append(distances[-1] + _haversine_m(previous.point, current.point))
                self.position_distances[key] = distances
            found[carrier] = self.ordered_positions[key]
        return found

    def clear(self) -> None:
        self.routes.clear()

    def _changed(self, engineer_id: str, status: bool) -> None:
        self.revisions[engineer_id] = self.revisions.get(engineer_id, 0) + 1
        self.routes.pop(engineer_id, None)
        if status:
            self.status_revisions[engineer_id] = self.status_revisions.get(engineer_id, 0) + 1
            self.attempts.pop(engineer_id, None)
            self.latest.pop(engineer_id, None)

    def engineers(self) -> tuple[str, ...]:
        return tuple(sorted(self.positions.keys() | self.statuses.keys()))

    def until(self, facts: Sequence[Any], at_s: int) -> list[Any]:
        return list(facts[: bisect.bisect_right(facts, at_s, key=lambda fact: fact.at_s)])

    def latest_stages(self, engineer_id: str, at_s: int) -> dict[str, str]:
        facts = self.statuses.get(engineer_id, ())
        revision = self.status_revisions.get(engineer_id, 0)
        cached = self.latest.get(engineer_id)
        if cached is not None and cached[0] == revision and cached[1] <= at_s:
            start, stages = cached[2], cached[3].copy()
        else:
            start, stages = 0, {}
        end = bisect.bisect_right(facts, at_s, key=lambda fact: fact.at_s)
        for fact in facts[start:end]:
            if fact.status in STAGES:
                stages[fact.order_id] = fact.status
        self.latest[engineer_id] = (revision, at_s, end, stages)
        return stages

    def latest_position(self, engineer_id: str, at_s: int) -> PositionFact | None:
        marks = (
            facts[end - 1]
            for facts in self.tracks(engineer_id).values()
            if (end := bisect.bisect_right(facts, at_s, key=lambda fact: fact.at_s))
        )
        return _latest_mark(marks)

    def route(self, engineer_id: str, at_s: int) -> Route:
        revision = self.revisions.get(engineer_id, 0)
        cached = self.routes.get(engineer_id)
        if cached is not None and cached[0] == revision and cached[1] == at_s:
            return cached[2]
        positions = _preferred_track(self.tracks(engineer_id), at_s)
        end = bisect.bisect_right(positions, at_s, key=lambda fact: fact.at_s)
        distances = self.position_distances.get((engineer_id, positions[0].carrier), ()) if positions else ()
        def travel(depart: int, arrive: int) -> int:
            first = bisect.bisect_left(positions, depart, key=lambda fact: fact.at_s)
            last = bisect.bisect_right(positions, arrive, key=lambda fact: fact.at_s)
            return round(distances[last - 1] - distances[first]) if last - first > 1 else 0
        statuses = self.statuses.get(engineer_id, ())
        status_end = bisect.bisect_right(statuses, at_s, key=lambda fact: fact.at_s)
        cached_attempts = self.attempts.get(engineer_id)
        if cached_attempts is not None and cached_attempts[0] == status_end:
            attempts = cached_attempts[1]
        else:
            attempts = _attempts(itertools.islice(statuses, status_end))
            self.attempts[engineer_id] = (status_end, attempts)
        visits = tuple(_actual_visit(attempt, travel_m=travel) for attempt in attempts)
        route = Route(
            engineer_id=engineer_id,
            visits=visits,
            end=visits[-1].finish if visits else 0,
            distance_m=round(distances[end - 1]) if end else 0,
            travel_min=sum(visit.travel_min for visit in visits),
            work_min=sum(visit.finish - visit.start for visit in visits),
            wait_min=sum(visit.start - visit.arrive for visit in visits),
        )
        self.routes[engineer_id] = (revision, at_s, route)
        return route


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
        self._catalog: dict[str, dict[str, dict[str, Any]]] = {}
        self._global_catalog: dict[str, dict[str, Any]] = {}
        self._journals: dict[str, list[Entry]] = {}
        self._last: dict[Key, tuple[str, int]] = {}
        self._layers: dict[str, tuple[Change, ...]] = {}
        self._replies: dict[tuple[Actor | None, str], Committed] = {}
        self._cache: dict[tuple[str, int], Evaluation] = {}
        self._stored_journals: dict[str, list[dict[str, Any]]] = {}
        self._stored_layers: dict[str, list[dict[str, Any]]] = {}
        self._journal_written: dict[str, int] = {}
        self._last_seq: dict[str, int] = {}
        self._indexes: dict[str, _DayIndex] = {}
        self._reply_pending: list[dict[str, Any]] = []
        self._pending: list[_Pending] = []
        self.lock = threading.RLock()
        _make_directory(root)
        self._lock_file = (root / ".lock").open("a+b")
        try:
            if os.name == "nt":
                import msvcrt

                # Windows also denies reads that overlap the lock. Reserve one byte
                # beyond EOF so backups can read the empty sentinel normally.
                self._lock_file.seek(1 << 24)
                try:
                    msvcrt.locking(self._lock_file.fileno(), msvcrt.LK_NBLCK, 1)
                except PermissionError as exc:
                    raise BlockingIOError from exc
            else:
                import fcntl

                fcntl.flock(self._lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            _sync_directory(root)
        except BlockingIOError as error:
            self._lock_file.close()
            raise ValueError(message(KERNEL, "store.locked", path=str(root))) from error
        except OSError:
            self._lock_file.close()
            raise

    @contextmanager
    def transaction(self) -> Iterator[None]:
        with self.lock:
            if self._lock_file.closed:
                raise ValueError(message(KERNEL, "store.closed", path=str(self._root)))
            yield

    def close(self) -> None:
        with self.lock:
            self._lock_file.close()

    def load(self) -> None:
        """Довести прерванную запись по метке, затем прочитать store.json и дни из root с миграцией записей."""
        self._finish()
        head = _read_json(self._root / "store.json") or {}
        self._global = self._decode_state(head.get("records", ()))
        self._last = {(item["kind"], item["id"]): (item["day"], item["seq"]) for item in head.get("last", ())}
        self._stored_layers = dict(head.get("layers", {}))
        self._layers = {plan_id: self._decode_changes(items) for plan_id, items in self._stored_layers.items()}
        self._cache = {
            (item["plan"], item["version"]): _adapter(Evaluation).validate_python(item["evaluation"])
            for item in head.get("schedules", ())
        }
        legacy = list(head.get("replies", ()))
        self._replies = {
            (Actor(**item["actor"]) if item["actor"] else None, item["request_id"]): Committed(**item["committed"])
            for item in legacy
        }
        self._reply_pending = [dict(item) for item in legacy]
        self._replies |= self._load_replies()
        self._global_catalog = _catalog_of(self._global, self._global_kinds)
        for path in sorted((self._root / "days").glob("*.json")):
            data = _read_json(path) or {}
            day_id = _check_day(data["day"])
            self._load_day(day_id, data)

    def _load_replies(self) -> dict[tuple[Actor | None, str], Committed]:
        found: dict[tuple[Actor | None, str], Committed] = {}
        for item in self._read_log(self._root / REPLIES_LOG, self._decode_reply):
            found[(Actor(**item["actor"]) if item["actor"] else None, item["request_id"])] = Committed(
                **item["committed"]
            )
        return found

    def _decode_reply(self, item: Mapping[str, Any]) -> None:
        Actor(**item["actor"]) if item["actor"] else None
        Committed(**item["committed"])
        item["request_id"]

    def _read_log(self, path: Path, validate: Callable[[Mapping[str, Any]], Any]) -> list[dict[str, Any]]:
        if not path.exists():
            return []
        data = path.read_bytes()
        found: list[dict[str, Any]] = []
        end = 0
        for number, line in enumerate(data.split(b"\n")[:-1], start=1):
            try:
                item = json.loads(line.decode("utf-8"))
                if not isinstance(item, dict):
                    raise TypeError("record must be an object")
                validate(item)
            except Exception as error:
                raise ValueError(message(KERNEL, "store.record", path=str(path), line=number)) from error
            found.append(item)
            end += len(line) + 1
        if end != len(data):
            with path.open("r+b") as file:
                file.truncate(end)
                file.flush()
                os.fsync(file.fileno())
        return found

    def _load_day(self, day_id: str, data: Mapping[str, Any]) -> None:
        """Снимок дня и дописанный журнал: строки с уже известным seq пропускаются, обрыв строки кончает чтение."""
        state = self._decode_state(data["records"])
        stored = list(data["journal"])
        journal = [self._decode_entry(item) for item in stored]
        seen = {entry.seq for entry in journal}
        for item in self._read_log(self._journal_path(day_id), self._decode_entry):
            entry = self._decode_entry(item)
            if entry.seq in seen:
                continue
            for change in entry.changes:
                key = self._key(change)
                if key[0] in self._global_kinds:
                    continue
                if isinstance(change, Put):
                    state[key] = change.record
                else:
                    state.pop(key, None)
            seen.add(entry.seq)
            stored.append(item)
            journal.append(entry)
        journal.sort(key=lambda entry: entry.seq)
        self._days[day_id] = state
        self._stored_journals[day_id] = stored
        self._journals[day_id] = journal
        self._indexes[day_id] = _DayIndex.of(state)
        self._catalog[day_id] = _catalog_of(state, self._global_kinds, outside=True)
        self._journal_written[day_id] = len(journal)
        self._last_seq[day_id] = journal[-1].seq if journal else 0

    def _journal_path(self, day_id: str) -> Path:
        return self._root / "days" / f"{day_id}{JOURNAL_SUFFIX}"

    @_writable
    def save(self) -> None:
        try:
            self._finish()
            self._commit()
        except OSError:
            if not self._lock_file.closed:
                self._roll_back()
            raise
        self._pending.clear()
        with suppress(OSError):
            self._finish()

    def _commit(self) -> None:
        """Подготовить снимки и добавления под одной меткой восстановления."""
        dirty = {name for item in self._pending for name in item.files}
        days = sorted(dirty - {None}, key=str)
        files = {
            self._root / "days" / f"{day_id}.json": self._day_file(day_id)
            for day_id in days
            if not self._day_exists(day_id)
        }
        if None in dirty:
            files[self._root / "store.json"] = self._head_file()
        appends = {self._journal_path(day_id): self._journal_tail(day_id) for day_id in days if self._day_exists(day_id)}
        appends = {path: items for path, items in appends.items() if items}
        if self._reply_pending:
            appends[self._root / REPLIES_LOG] = list(self._reply_pending)
        if not files and not appends:
            return
        self._write_snapshots(files, appends)
        for day_id in days:
            self._journal_written[day_id] = len(self._stored_journals.get(day_id, ()))
        self._reply_pending.clear()

    def _write_snapshots(
        self, files: Mapping[Path, Mapping[str, Any]], appends: Mapping[Path, Sequence[Mapping[str, Any]]]
    ) -> None:
        mark = self._root / COMMIT_MARK
        published = False
        try:
            for path, data in files.items():
                _write_json(_temporary(path), data)
            additions = [
                {
                    "path": path.relative_to(self._root).as_posix(),
                    "size": path.stat().st_size if path.exists() else 0,
                    "items": items,
                }
                for path, items in appends.items()
            ]
            _write_json(
                _temporary(mark),
                {"files": [path.relative_to(self._root).as_posix() for path in files], "appends": additions},
            )
            os.replace(_temporary(mark), mark)
            published = True
            _sync_directory(mark.parent)
        except OSError:
            if published:
                try:
                    mark.unlink()
                    _sync_directory(mark.parent)
                except OSError:
                    self.close()
                    raise
            for path in (*files, mark):
                with suppress(OSError):
                    _temporary(path).unlink(missing_ok=True)
            raise

    def _day_exists(self, day_id: str) -> bool:
        return (self._root / "days" / f"{day_id}.json").exists()

    def _journal_tail(self, day_id: str) -> list[dict[str, Any]]:
        written = self._journal_written.get(day_id, 0)
        return self._stored_journals.get(day_id, [])[written:]

    def _finish(self) -> None:
        """Временные файлы из метки на свои места, затем метку удалить; уже заменённые пропускаются."""
        mark = self._root / COMMIT_MARK
        data = _read_json(mark)
        if data is None:
            return
        for addition in data.get("appends", ()):
            path = self._root / addition["path"]
            if path.exists():
                with path.open("r+b") as file:
                    file.truncate(addition["size"])
                    file.flush()
                    os.fsync(file.fileno())
            _append_jsonl(path, addition["items"])
        for name in data["files"]:
            if _temporary(self._root / name).exists():
                os.replace(_temporary(self._root / name), self._root / name)
        directories = {(self._root / name).parent for name in data["files"]}
        directories.update((self._root / item["path"]).parent for item in data.get("appends", ()))
        for directory in sorted(directories):
            _sync_directory(directory)
        mark.unlink()
        _sync_directory(mark.parent)

    def _roll_back(self) -> None:
        """Отмена несохранённых изменений этого потока, кроме следствий записи с диска; чужие ждут своего save."""
        unsaved = {item.entry for item in self._pending}
        own = [
            item
            for item in self._pending
            if item.thread == threading.get_ident() and (item.cause is None or item.cause in unsaved)
        ]
        for item in reversed(own):
            for step in reversed(item.undo):
                step()
        for day_id in {item.entry[0] for item in own if item.entry is not None}:
            journal = self._journals.get(day_id, ())
            self._last_seq[day_id] = journal[-1].seq if journal else 0
        self._pending = [item for item in self._pending if item not in own]
        self._reply_pending = [
            item
            for item in self._reply_pending
            if self._replies.get((Actor(**item["actor"]) if item["actor"] else None, item["request_id"]))
            == Committed(**item["committed"])
        ]

    def _track(
        self,
        files: Iterable[str | None],
        *undo: Callable[[], None],
        cause: tuple[str, int] | None = None,
        entry: tuple[str, int] | None = None,
    ) -> None:
        self._pending.append(_Pending(frozenset(files), list(undo), cause, entry))

    def _day_file(self, day_id: str) -> dict[str, Any]:
        records = self._encode_state(self._days.get(day_id, {}))
        return {"day": day_id, "records": records, "journal": self._stored_journals.get(day_id, [])}

    def _head_file(self) -> dict[str, Any]:
        last = [{"kind": kind, "id": key, "day": day, "seq": seq} for (kind, key), (day, seq) in self._last.items()]
        records = self._encode_state(self._global)
        schedules = [
            {"plan": plan_id, "version": version, "evaluation": _schedule_json(item)}
            for (plan_id, version), item in self._cache.items()
        ]
        head = {"records": records, "last": last, "layers": self._stored_layers}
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
            "layers": {plan_id: self._encode_changes(changes) for plan_id, changes in entry.layers.items()},
        }

    def _decode_entry(self, item: Mapping[str, Any]) -> Entry:
        return Entry(**{
            **item,
            "actor": Actor(**item["actor"]),
            "changes": self._decode_changes(item["changes"]),
            "undo": self._decode_changes(item["undo"]),
            "layers": {plan_id: self._decode_changes(changes) for plan_id, changes in item.get("layers", {}).items()},
        })

    def _key(self, change: Change) -> Key:
        if isinstance(change, Put):
            return _kind_name(self._kinds, type(change.record)), change.record.id
        return _kind_name(self._kinds, change.kind), change.id

    @_locked
    def days(self) -> tuple[Day, ...]:
        found = [record for catalog in self._catalog.values() for record in catalog.get("day", {}).values()]
        return tuple(sorted(found, key=lambda day: (day.date, day.id)))

    @_locked
    def records(
        self, day_id: str, plan_id: str | None = None, basis: int | None = None, changes: Sequence[Change] = ()
    ) -> Records:
        current = plan_id is None and basis is None and not changes
        state = _Merged(self._global, self._days.get(day_id, {})) if current else self._global | self._days.get(day_id, {})
        later = [entry for entry in reversed(self._journals.get(day_id, ())) if entry.seq > basis] if basis is not None else []
        drafts = [change for plan in self._lineage(state, plan_id) for change in self._layers.get(plan, ())]
        for change in [undo for entry in later for undo in entry.undo] + drafts + list(changes):
            key = self._key(change)
            if isinstance(change, Put):
                state[key] = change.record
            else:
                state.pop(key, None)
        index = self._indexes.get(day_id) if current else None
        catalog = {**self._global_catalog, **self._catalog.get(day_id, {})} if current else None
        return _Records(state, self._kinds, index, catalog)

    def _lineage(self, state: Mapping[Key, Any], plan_id: str | None) -> list[str]:
        chain: list[str] = []
        while plan_id is not None and plan_id not in chain:
            chain.insert(0, plan_id)
            plan = state.get(("plan", plan_id))
            plan_id = plan.parent_id if plan else None
        return chain

    def reply(self, request_id: str, actor: Actor | None = None) -> Committed | None:
        return self._replies.get((actor, request_id))

    @_writable
    def remember(self, request_id: str, committed: Committed, actor: Actor | None = None) -> None:
        cause = None if committed.day_id is None else (committed.day_id, committed.seq)
        self._track(set(), _restorer(self._replies, (actor, request_id)), cause=cause)
        self._replies[(actor, request_id)] = committed
        self._reply_pending.append(
            {
                "actor": asdict(actor) if actor else None,
                "request_id": request_id,
                "committed": committed.model_dump(mode="json"),
            }
        )

    def cached(self, plan_id: str, version: int) -> Evaluation | None:
        return self._cache.get((plan_id, version))

    @_writable
    def cache(self, plan_id: str, version: int, evaluation: Evaluation) -> None:
        if (plan_id, version) in self._cache:
            return
        self._track({None}, _restorer(self._cache, (plan_id, version)))
        self._cache[(plan_id, version)] = evaluation

    def layer(self, plan_id: str) -> tuple[Change, ...]:
        return self._layers.get(plan_id, ())

    @_writable
    def set_layer(self, plan_id: str, changes: Sequence[Change]) -> None:
        self._track({None}, _restorer(self._stored_layers, plan_id), _restorer(self._layers, plan_id))
        self._stored_layers[plan_id] = self._encode_changes(changes)
        self._layers[plan_id] = tuple(changes)

    @_locked
    def journal(self, day_id: str, since: int = 0) -> tuple[Entry, ...]:
        return tuple(entry for entry in self._journals.get(day_id, ()) if entry.seq > since)

    @_locked
    def last_seq(self, day_id: str) -> int:
        return self._last_seq.get(day_id, 0)

    @_writable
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
        layers: Mapping[str, tuple[Change, ...]] | None = None,
    ) -> Entry:
        _check_day(day_id)
        keys = [self._key(change) for change in changes]
        journal = self._journals.setdefault(day_id, [])
        entry = Entry(
            seq=journal[-1].seq + 1 if journal else 1,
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
            layers=dict(layers or {}),
        )
        undo = [lambda: self._forget_empty(day_id)]
        for key, change in zip(keys, changes, strict=True):
            undo += self._write(day_id, entry.seq, key, change)
        stored, encoded = self._stored_journals.setdefault(day_id, []), self._encode_entry(entry)
        journal.append(entry)
        self._last_seq[day_id] = entry.seq
        stored.append(encoded)
        undo += [lambda: journal.remove(entry), lambda: stored.remove(encoded)]
        files = {day_id, *(None for kind, _ in keys if kind in self._global_kinds)}
        self._track(files, *undo, cause=None if cause is None else (day_id, cause), entry=(day_id, entry.seq))
        return entry

    def _forget_empty(self, day_id: str) -> None:
        if not self._journals.get(day_id):
            for place in (self._days, self._journals, self._stored_journals):
                place.pop(day_id, None)

    def last_change(self, kind: type, id: str) -> tuple[str, int] | None:
        return self._last.get((self._kinds.get(kind, ""), id))

    def _write(self, day_id: str, seq: int, key: Key, change: Change) -> list[Callable[[], None]]:
        state = self._days.setdefault(day_id, {})
        undo: list[Callable[[], None]] = []
        if key[0] in self._global_kinds:
            state = self._global
            undo.append(_restorer(self._last, key))
            self._last[key] = (day_id, seq)
        before = state.get(key)
        undo.append(_restorer(state, key))
        index = self._indexes.setdefault(day_id, _DayIndex())
        after = change.record if isinstance(change, Put) else None
        undo.append(self._cataloged(day_id, key[0], key[1], before, after))
        if isinstance(change, Put):
            state[key] = change.record
            undo.append(self._indexed(index, before, put=False))
            undo.append(self._indexed(index, change.record, put=True))
        else:
            state.pop(key, None)
            undo.append(self._indexed(index, before, put=False))
        return undo

    def _cataloged(self, day_id: str, kind: str, id: str, before: Any, after: Any) -> Callable[[], None]:
        if kind.startswith(FACT_PREFIX):
            return lambda: None
        catalog = self._global_catalog if kind in self._global_kinds else self._catalog.setdefault(day_id, {})
        seen = catalog.get(kind, {})
        changed = {key: value for key, value in seen.items() if key != id}
        if after is not None:
            changed[id] = after
        catalog[kind] = changed
        return lambda: catalog.__setitem__(kind, seen)

    def _indexed(self, index: _DayIndex, record: Any, put: bool) -> Callable[[], None]:
        if isinstance(record, (PositionFact, StatusFact)):
            if put:
                index.add(record)
                return lambda: index.remove(record)
            index.remove(record)
            return lambda: index.add(record)
        if isinstance(record, (Order, Engineer)):
            index.clear()
        return lambda: None


def actual_routes(records: Records, until_s: int) -> Mapping[str, Route]:
    """Фактическое расписание из StatusFact и PositionFact дня до секунды until_s, той же формы, что плановое."""
    index = getattr(records, "index", None)
    if index is not None:
        return MappingProxyType({
            engineer_id: index.route(engineer_id, until_s)
            for engineer_id in index.engineers()
            if any(facts and facts[0].at_s <= until_s for facts in (
                _preferred_track(index.tracks(engineer_id), until_s), index.statuses.get(engineer_id)
            ))
        })
    statuses = sorted((fact for fact in records.all(StatusFact) if fact.at_s <= until_s), key=lambda fact: fact.at_s)
    positions = sorted((fact for fact in records.all(PositionFact) if fact.at_s <= until_s), key=lambda fact: fact.at_s)
    by_status = _group(statuses)
    by_position = _position_tracks(positions, until_s)
    return MappingProxyType({
        engineer_id: _actual_route(engineer_id, by_status.get(engineer_id, ()), by_position.get(engineer_id, ()))
        for engineer_id in sorted(by_status.keys() | by_position.keys())
    })


def _catalog_of(state: Mapping[Key, Any], globals_: set[str], outside: bool = False) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for (kind, id), record in state.items():
        if kind.startswith(FACT_PREFIX) or (outside and kind in globals_):
            continue
        found.setdefault(kind, {})[id] = record
    return found


def _group(facts: Iterable[StatusFact | PositionFact]) -> dict[str, list[Any]]:
    grouped: dict[str, list[Any]] = {}
    for fact in facts:
        grouped.setdefault(fact.engineer_id, []).append(fact)
    return grouped


def _preferred_track(tracks: Mapping[str, Sequence[PositionFact]], at_s: int) -> Sequence[PositionFact]:
    for carrier in sorted(tracks, key=lambda carrier: (carrier != "person", carrier != "car", carrier)):
        facts = tracks[carrier]
        if facts and facts[0].at_s <= at_s:
            return facts
    return ()


def _latest_mark(facts: Iterable[PositionFact]) -> PositionFact | None:
    return max(
        facts,
        key=lambda fact: (fact.carrier != "car", fact.at_s, fact.carrier == "person", fact.id),
        default=None,
    )


def _position_tracks(facts: Iterable[PositionFact], at_s: int) -> dict[str, Sequence[PositionFact]]:
    tracks: dict[str, dict[str, list[PositionFact]]] = {}
    for fact in facts:
        tracks.setdefault(fact.engineer_id, {}).setdefault(fact.carrier, []).append(fact)
    return {engineer: _preferred_track(carriers, at_s) for engineer, carriers in tracks.items()}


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


def _attempts(statuses: Iterable[StatusFact]) -> list[list[StatusFact]]:
    running: dict[str, list[StatusFact]] = {}
    closed: list[list[StatusFact]] = []
    for fact in statuses:
        running.setdefault(fact.order_id, []).append(fact)
        if fact.status in (FINISHED, INTERRUPTED):
            closed.append(running.pop(fact.order_id))
    return sorted(closed + list(running.values()), key=lambda attempt: attempt[0].at_s)


def _actual_visit(
    attempt: list[StatusFact], positions: Sequence[PositionFact] = (), travel_m: Callable[[int, int], int] | None = None
) -> Visit:
    depart, arrive, start, finish = _stage_seconds(attempt)
    return Visit(
        order_id=attempt[0].order_id,
        depart=depart // 60,
        arrive=arrive // 60,
        start=start // 60,
        finish=finish // 60,
        travel_min=arrive // 60 - depart // 60,
        travel_m=travel_m(depart, arrive) if travel_m is not None else _distance_m(
            [fact.point for fact in positions if depart <= fact.at_s <= arrive]
        ),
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
    """Состояние в at_s: визиты по фактам, иначе planned; заморозка, перерыв, место, нагрузка с прерванной дорогой."""
    actual = actual_routes(records, at_s)
    orders = {order.id: order for order in records.all(Order)}
    index = getattr(records, "index", None)
    if index is not None:
        latest = {
            (engineer_id, order_id): status
            for engineer_id in index.engineers()
            for order_id, status in index.latest_stages(engineer_id, at_s).items()
        }
        latest_mark = {
            engineer_id: mark
            for engineer_id in index.positions
            if (mark := index.latest_position(engineer_id, at_s)) is not None
        }
    else:
        statuses = sorted((fact for fact in records.all(StatusFact) if fact.at_s <= at_s), key=lambda fact: fact.at_s)
        latest = {(fact.engineer_id, fact.order_id): fact.status for fact in statuses if fact.status in STAGES}
        marks = sorted((fact for fact in records.all(PositionFact) if fact.at_s <= at_s), key=lambda fact: fact.at_s)
        latest_mark = {engineer: _latest_mark(facts) for engineer, facts in _group(marks).items()}
    engineers: dict[str, EngineerState] = {}
    for engineer in records.all(Engineer):
        own = actual.get(engineer.id, Route(engineer.id))
        plan = planned.get(engineer.id, Route(engineer.id))
        reached = {order: STAGES.index(status) for (whose, order), status in latest.items() if whose == engineer.id}
        done = _frozen_visits(own, plan, reached, at_s)
        mark = latest_mark.get(engineer.id)
        cut = [visit for visit in own.visits if not visit.frozen]
        engineers[engineer.id] = EngineerState(
            engineer_id=engineer.id,
            free_at=max([at_s // 60] + [visit.finish for visit in done]),
            position=_position(done, mark, orders),
            done=done,
            load_min=sum(visit.travel_min + visit.finish - visit.start for visit in done)
            + sum(visit.travel_min for visit in cut),
            distance_m=sum(visit.travel_m for visit in (*done, *cut)),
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
    """Визиты с фактами по фактам, без фактов по плану, но выезд не раньше конца предыдущего визита."""
    with_facts = {visit.order_id for visit in actual.visits}
    plan = {visit.order_id: visit for visit in planned.visits}
    done = [
        _rest_from_plan(visit, plan[visit.order_id], reached[visit.order_id], planned.break_span)
        if visit.order_id in plan
        else visit
        for visit in actual.visits
        if visit.frozen
    ]
    ends = {visit.order_id: visit.finish for visit in done}
    free = 0
    for visit in planned.visits:
        if visit.order_id in with_facts:
            free = max(free, ends.get(visit.order_id, free))
            continue
        depart = max(visit.depart, free)
        if depart * 60 <= at_s:
            moved = replace(visit, depart=depart, frozen=True)
            if depart > visit.depart:
                moved = _rest_from_plan(moved, visit, STAGES.index(DEPARTED), planned.break_span)
            done.append(moved)
            free = moved.finish
    return tuple(sorted(done, key=lambda visit: (visit.depart, visit.finish)))


def _rest_from_plan(visit: Visit, planned: Visit, reached: int, pause: tuple[int, int] | None) -> Visit:
    """Визит в работе: этапы после последнего факта по плановым дороге и работе от него, начало не раньше планового."""
    rested = pause is not None and pause[0] <= visit.depart
    leg = planned.travel_min if rested else planned.arrive - planned.depart
    arrive = visit.arrive if reached >= STAGES.index(ARRIVED) else visit.depart + leg
    start = visit.start if reached >= STAGES.index(STARTED) else max(arrive, planned.start)
    finish = visit.finish if reached >= STAGES.index(FINISHED) else start + planned.finish - planned.start
    travel_m = visit.travel_m if reached >= STAGES.index(ARRIVED) else planned.travel_m
    travel_min = arrive - visit.depart
    return replace(visit, arrive=arrive, start=start, finish=finish, travel_min=travel_min, travel_m=travel_m)


def _position(done: tuple[Visit, ...], mark: PositionFact | None, orders: Mapping[str, Order]) -> Point | None:
    end_s = done[-1].finish * 60 if done else -1
    if mark is not None and mark.at_s > end_s:
        return mark.point
    order = orders.get(done[-1].order_id) if done else None
    return order.point if order else None
