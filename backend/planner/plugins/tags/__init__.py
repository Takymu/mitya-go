"""Плагин tags: метки диспетчера на заявки дня и инженеров штата, списки меток с целями и счётчиками."""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import quote

from pydantic import BaseModel, Field, ValidationError

from planner.kernel import FROZEN
from planner.kernel.api import PluginApi, Query, View, query_spec
from planner.kernel.changes import Block, Change, Delete, Put
from planner.kernel.manifest import Manifest
from planner.kernel.messages import message
from planner.kernel.records import Engineer, Order, RecordType
from planner.kernel.views import NoArgs

ID = "tags"
MAX_TAG = 40
MAX_TAGS = 20
ORDER = "order"
ENGINEER = "engineer"
TargetKind = Literal["order", "engineer"]
HIDDEN = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})


class Settings(BaseModel):
    """Предел меток на одну цель, не больше двадцати."""

    model_config = FROZEN

    max_tags: int = Field(default=MAX_TAGS, ge=1, le=MAX_TAGS)


@dataclass(frozen=True)
class OrderTag:
    """Метка заявки дня: id строится из метки без учёта регистра, поле tag хранит первое написание."""

    id: str
    target_kind: str
    target_id: str
    tag: str


@dataclass(frozen=True)
class EngineerTag:
    """Метка инженера штата, общая для дней этого штата."""

    id: str
    target_kind: str
    target_id: str
    tag: str
    workforce_id: str = ""


Tag = OrderTag | EngineerTag


class TagArgs(BaseModel):
    """Вид цели, номер цели и метка."""

    model_config = FROZEN

    target_kind: TargetKind
    target_id: str = Field(min_length=1)
    tag: str


class TagTarget(BaseModel):
    """Цель метки в ответе запроса."""

    model_config = FROZEN

    target_kind: TargetKind
    target_id: str


class TagGroup(BaseModel):
    """Метка со своими целями и числом целей по видам."""

    model_config = FROZEN

    tag: str
    count: int
    orders: int
    engineers: int
    targets: list[TagTarget]


MANIFEST = Manifest(
    id=ID,
    version="1.0.0",
    contract="1.0",
    settings=Settings.model_json_schema(),
    fields={"engineer": {"workforce_id": {"type": "string"}}},
    queries={"list": query_spec(NoArgs, list[TagGroup])},
    i18n=ID,
)


def register(api: PluginApi) -> None:
    """Записи меток заявок и инженеров, команды добавления и снятия, запрос списка."""
    api.add("records", RecordType(f"{ID}.order", OrderTag))
    api.add("records", RecordType(f"{ID}.engineer", EngineerTag, scope="global"))
    api.add("commands", add, "add")
    api.add("commands", remove, "remove")
    api.add("queries", Query(list_tags, NoArgs, list[TagGroup]), "list")


def add(args: Mapping[str, Any], view: View) -> Sequence[Change] | Block:
    """Добавляет метку цели: повтор по регистру ничего не меняет, больше предела меток отказ."""
    parsed = _read(args)
    if isinstance(parsed, Block):
        return parsed
    tag = _tag(parsed.tag)
    if isinstance(tag, Block):
        return tag
    target = _target(parsed, view)
    if isinstance(target, Block):
        return target
    target_id, workforce = target
    known = _own(parsed.target_kind, target_id, workforce, view)
    if any(item.tag.casefold() == tag.casefold() for item in known):
        return []
    limit = Settings.model_validate(view.settings).max_tags
    if len(known) >= limit:
        return Block(message(ID, "limit", max=limit))
    return [_put(parsed.target_kind, target_id, workforce, tag)]


def remove(args: Mapping[str, Any], view: View) -> Sequence[Change] | Block:
    """Снимает метку цели без учёта регистра; снятие отсутствующей метки ничего не меняет."""
    parsed = _read(args)
    if isinstance(parsed, Block):
        return parsed
    tag = _tag(parsed.tag)
    if isinstance(tag, Block):
        return tag
    target = _target(parsed, view)
    if isinstance(target, Block):
        return target
    target_id, workforce = target
    found = next(
        (item for item in _own(parsed.target_kind, target_id, workforce, view) if item.tag.casefold() == tag.casefold()),
        None,
    )
    return [Delete(type(found), found.id)] if found else []


def list_tags(args: Mapping[str, Any], view: View) -> list[TagGroup]:
    """Метки заявок дня и инженеров этого дня по общему написанию без учёта регистра, с целями и счётчиками."""
    orders = {order.id for order in view.all(Order)}
    engineers = {(_workforce(engineer), engineer.id) for engineer in view.all(Engineer)}
    grouped: dict[str, dict[str, Any]] = {}
    for item in view.all(OrderTag):
        if item.target_id in orders:
            _count(grouped, item)
    for item in view.all(EngineerTag):
        if (item.workforce_id, item.target_id) in engineers:
            _count(grouped, item)
    return [_group(item) for item in (grouped[key] for key in sorted(grouped))]


def _read(args: Mapping[str, Any]) -> TagArgs | Block:
    try:
        return TagArgs.model_validate(args)
    except ValidationError:
        return Block(message(ID, "args"))


def _tag(given: str) -> str | Block:
    tag = unicodedata.normalize("NFC", given).strip()
    if not tag:
        return Block(message(ID, "tag.empty"))
    if len(tag) > MAX_TAG:
        return Block(message(ID, "tag.long", max=MAX_TAG))
    if any(unicodedata.category(character) in HIDDEN for character in tag):
        return Block(message(ID, "tag.control"))
    return tag


def _target(parsed: TagArgs, view: View) -> tuple[str, str] | Block:
    if parsed.target_kind == ORDER:
        if view.get(Order, parsed.target_id) is None:
            return Block(message(ID, "order.unknown", order=parsed.target_id))
        return parsed.target_id, ""
    engineer = view.get(Engineer, parsed.target_id)
    if engineer is None:
        return Block(message(ID, "engineer.unknown", engineer=parsed.target_id))
    return parsed.target_id, _workforce(engineer)


def _own(target_kind: str, target_id: str, workforce: str, view: View) -> list[Tag]:
    if target_kind == ORDER:
        return [item for item in view.all(OrderTag) if item.target_id == target_id]
    return [
        item
        for item in view.all(EngineerTag)
        if (item.target_id, item.workforce_id) == (target_id, workforce)
    ]


def _put(target_kind: str, target_id: str, workforce: str, tag: str) -> Change:
    if target_kind == ORDER:
        return Put(OrderTag(_key(ORDER, target_id, tag.casefold()), ORDER, target_id, tag))
    return Put(EngineerTag(_key(ENGINEER, workforce, target_id, tag.casefold()), ENGINEER, target_id, tag, workforce))


def _key(*parts: str) -> str:
    return ":".join(quote(part, safe="") for part in parts)


def _workforce(engineer: Engineer) -> str:
    return str(engineer.fields.get("workforce_id") or "")


def _count(grouped: dict[str, dict[str, Any]], item: Tag) -> None:
    key = item.tag.casefold()
    group = grouped.setdefault(key, {"tag": item.tag, "targets": set()})
    group["tag"] = min(group["tag"], item.tag)
    group["targets"].add((item.target_kind, item.target_id))


def _group(found: Mapping[str, Any]) -> TagGroup:
    targets = sorted(found["targets"], key=lambda item: (item[0] != ORDER, item[1]))
    return TagGroup(
        tag=found["tag"],
        count=len(targets),
        orders=sum(kind == ORDER for kind, _ in targets),
        engineers=sum(kind == ENGINEER for kind, _ in targets),
        targets=[TagTarget(target_kind=kind, target_id=target_id) for kind, target_id in targets],
    )
