"""Привязка устройства инженера: ссылка с токеном, лицо по токену, свой инженер для устройства и статус на связи."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

from pydantic import BaseModel, Field, SecretStr

from planner.kernel import FROZEN
from planner.kernel.api import Moment, View
from planner.kernel.changes import REDO, UNDO, Actor, Block, Change, Delete, Put, Reply
from planner.kernel.messages import Message, message
from planner.kernel.records import Engineer, PositionFact, StatusFact
from planner.kernel.settings import DEPLOYER_ONLY

PLUGIN = "engineer-link"
DEVICE = "device"
PAGE = "engineer-app.day"
FIELD_COMMANDS = frozenset({"field-http.push", "field-http.tracker", "engineer-app.mark"})
MIN_SECRET = 32


class Settings(BaseModel):
    """Сколько секунд без фактов инженер ещё на связи; адрес сервера для ссылки и секрет токенов (только деплойер)."""

    model_config = FROZEN

    online_after_s: int = Field(default=120, ge=10, le=3600)
    link_base: str = Field(default="", json_schema_extra=DEPLOYER_ONLY)
    secret: SecretStr = Field(default=SecretStr(""), json_schema_extra=DEPLOYER_ONLY)


@dataclass(frozen=True)
class DeviceLink:
    """Привязка устройства к инженеру id: хеш токена вместо токена, id устройства и момент выдачи."""

    id: str
    device_id: str
    token_sha256: str
    issued_at: str


class Link(BaseModel):
    """Ссылка для QR: страница инженера с токеном во фрагменте адреса, который браузер не шлёт на сервер."""

    model_config = FROZEN

    engineer_id: str
    url: str
    issued_at: str


class Me(BaseModel):
    """Инженер, за которого говорит устройство."""

    model_config = FROZEN

    engineer_id: str


class Presence(BaseModel):
    """На связи ли инженер: есть ли привязка, секунда дня и источник последнего факта, текст значка."""

    model_config = FROZEN

    engineer_id: str
    linked: bool
    online: bool
    last_seen_s: int | None
    source: str
    message: Message


def issue(args: Mapping[str, Any], view: View) -> Reply | Block:
    """Новая привязка с новым токеном, ссылка с токеном только в ответе; прежний токен перестаёт действовать."""
    engineer_id = str(args.get("engineer_id", ""))
    if view.get(Engineer, engineer_id) is None:
        return Block(message(PLUGIN, "unknown-engineer", engineer=engineer_id))
    secret = secret_of(view)
    if secret is None:
        return Block(message(PLUGIN, "secret.missing", length=MIN_SECRET))
    base = Settings.model_validate(view.settings).link_base.rstrip("/")
    if not base.startswith(("http://", "https://")):
        return Block(message(PLUGIN, "link-base.missing"))
    device_id = secrets.token_hex(8)
    token = token_for(secret, engineer_id, device_id)
    url = f"{base}/?page={PAGE}&engineers={quote(engineer_id, safe='')}#token={token}"
    shown = Link(engineer_id=engineer_id, url=url, issued_at=view.now)
    return Reply((Put(DeviceLink(engineer_id, device_id, sha256(token), view.now)),), shown.model_dump(), secret=True)


def revoke(args: Mapping[str, Any], view: View) -> list[Change]:
    """Снимает привязку инженера: его токен больше не действует; без привязки ничего не меняет."""
    engineer_id = str(args.get("engineer_id", ""))
    return [Delete(DeviceLink, engineer_id)] if view.get(DeviceLink, engineer_id) else []


def me(args: Mapping[str, Any], view: View) -> Me:
    """Инженер устройства из токена запроса."""
    if view.actor.kind != DEVICE or view.actor.subject is None:
        raise ValueError(message(PLUGIN, "token.missing"))
    return Me(engineer_id=view.actor.subject)


def presence(args: Mapping[str, Any], view: View) -> list[Presence]:
    """Инженеры дня по id с последним фактом с поля не позже часов вида."""
    now = view.day.at_s
    facts = [fact for kind in (PositionFact, StatusFact) for fact in view.all(kind) if fact.at_s <= now]
    last = {fact.engineer_id: fact for fact in sorted(facts, key=lambda fact: fact.at_s)}
    linked = {item.id for item in view.all(DeviceLink)}
    window_s = Settings.model_validate(view.settings).online_after_s
    engineers = sorted(engineer.id for engineer in view.all(Engineer))
    return [presence_of(engineer, engineer in linked, last.get(engineer), now, window_s) for engineer in engineers]


def presence_of(
    engineer_id: str, linked: bool, seen: PositionFact | StatusFact | None, now: int, window_s: int
) -> Presence:
    """На связи привязанный инженер, чей последний факт не старше window_s секунд."""
    silent_s = now - seen.at_s if seen else None
    online = linked and silent_s is not None and silent_s <= window_s
    return Presence(
        engineer_id=engineer_id,
        linked=linked,
        online=online,
        last_seen_s=seen.at_s if seen else None,
        source=seen.source if seen else "",
        message=badge(linked, online, silent_s),
    )


def badge(linked: bool, online: bool, silent_s: int | None) -> Message:
    """Текст значка: не привязан, на связи, ещё не выходил на связь или сколько минут нет связи, не меньше одной."""
    if not linked:
        return message(PLUGIN, "not-linked")
    if online:
        return message(PLUGIN, "online")
    if silent_s is None:
        return message(PLUGIN, "never-seen")
    return message(PLUGIN, "offline", minutes=max(1, silent_s // 60))


def resolve_device(token: str, view: View) -> Actor | None:
    """Лицо устройства по хешу токена и HMAC текущего секрета, сравнение за постоянное время; иначе None."""
    secret = secret_of(view)
    digest = sha256(token).encode()
    links = view.all(DeviceLink)
    found = next((item for item in links if hmac.compare_digest(item.token_sha256.encode(), digest)), None)
    if found is None or secret is None:
        return None
    if not hmac.compare_digest(token_for(secret, found.id, found.device_id).encode(), token.encode()):
        return None
    return Actor(kind=DEVICE, id=found.device_id, subject=found.id)


def own_engineer_only(moment: Moment, view: View) -> Block | None:
    """before:command и before:import: устройство живой привязки шлёт только команды поля за своего инженера."""
    call = moment.command
    if view.actor.kind != DEVICE:
        return None
    if not still_linked(view.actor, view):
        return Block(message(PLUGIN, "token.missing"))
    if call is not None and call.name in (UNDO, REDO):
        return None
    if call is None or call.name not in FIELD_COMMANDS:
        return Block(message(PLUGIN, "token.command"))
    if acts_for(view.actor, engineers_named(call.args)):
        return None
    return Block(message(PLUGIN, "token.other-engineer"))


def still_linked(actor: Actor, view: View) -> bool:
    """Привязка инженера устройства та же, по которой база впустила запрос: её не сняли и не выдали заново."""
    found = view.get(DeviceLink, actor.subject or "")
    return found is not None and found.device_id == actor.id


def acts_for(actor: Actor, engineers: list[Any]) -> bool:
    """Не устройство действует за кого угодно; устройство только за своего инженера и называет его."""
    return actor.kind != DEVICE or (bool(engineers) and all(engineer == actor.subject for engineer in engineers))


def engineers_named(value: Any) -> list[Any]:
    """Все значения ключей engineer_id в аргументах команды на любой глубине."""
    if isinstance(value, Mapping):
        own = [value["engineer_id"]] if "engineer_id" in value else []
        return own + [engineer for item in value.values() for engineer in engineers_named(item)]
    if isinstance(value, (list, tuple)):
        return [engineer for item in value for engineer in engineers_named(item)]
    return []


def secret_of(view: View) -> bytes | None:
    """Секрет деплойера, если он не короче MIN_SECRET символов."""
    secret = Settings.model_validate(view.settings).secret.get_secret_value()
    return secret.encode() if len(secret) >= MIN_SECRET else None


def token_for(secret: bytes, engineer_id: str, device_id: str) -> str:
    """Токен устройства: HMAC-SHA256 секрета по инженеру и устройству."""
    return hmac.new(secret, f"{engineer_id}:{device_id}".encode(), hashlib.sha256).hexdigest()


def sha256(token: str) -> str:
    """Хеш токена для хранения."""
    return hashlib.sha256(token.encode()).hexdigest()
