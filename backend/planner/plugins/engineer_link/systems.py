"""Привязка устройства инженера: ссылка с токеном, лицо по токену, свой инженер для устройства и статус на связи."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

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
TRACKER = "field-http.tracker"
FIELD_COMMANDS = frozenset({"field-http.push", TRACKER, "engineer-app.mark"})
MIN_SECRET = 32
SECRET_FILE = "secret"
LOG = logging.getLogger(__name__)


class Settings(BaseModel):
    """Сколько секунд без фактов инженер ещё на связи; адрес сервера для ссылки и секрет токенов (только деплойер)."""

    model_config = FROZEN

    online_after_s: int = Field(default=120, ge=10, le=3600)
    link_base: str = Field(default="", json_schema_extra=DEPLOYER_ONLY)
    secret: SecretStr = Field(default=SecretStr(""), json_schema_extra=DEPLOYER_ONLY)


@dataclass(frozen=True)
class DeviceLink:
    """Привязка устройства к инженеру дня: составной id, хеш токена, устройство и момент выдачи."""

    id: str
    device_id: str
    token_sha256: str
    issued_at: str
    day_id: str = ""
    engineer_id: str = ""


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


def issue(folder: Path, args: Mapping[str, Any], view: View) -> Reply | Block:
    """Новая привязка с новым токеном, ссылка с токеном только в ответе; прежний токен перестаёт действовать."""
    engineer_id = str(args.get("engineer_id", ""))
    if view.get(Engineer, engineer_id) is None:
        return Block(message(PLUGIN, "unknown-engineer", engineer=engineer_id))
    settings = Settings.model_validate(view.settings)
    secret = secret_of(settings, folder)
    if secret is None and settings.secret.get_secret_value():
        return Block(message(PLUGIN, "secret.missing", length=MIN_SECRET))
    if secret is None:
        return Block(message(PLUGIN, "secret.unavailable"))
    page_origin = args.get("page_origin", "")
    if not settings.link_base and page_origin and not valid_origin(page_origin):
        return Block(message(PLUGIN, "link-base.missing"))
    base = (settings.link_base or page_origin or view.base_url).rstrip("/")
    if not base.startswith(("http://", "https://")):
        return Block(message(PLUGIN, "link-base.missing"))
    device_id = secrets.token_hex(8)
    identity = link_id(view.day.day_id, engineer_id)
    token = token_for(secret, identity, device_id)
    url = f"{base}/?page={PAGE}&day={quote(view.day.day_id, safe='')}&engineers={quote(engineer_id, safe='')}#token={token}"
    shown = Link(engineer_id=engineer_id, url=url, issued_at=view.now)
    link = DeviceLink(identity, device_id, sha256(token), view.now, view.day.day_id, engineer_id)
    return Reply((Put(link),), shown.model_dump(), secret=True)


def valid_origin(value: Any) -> bool:
    if not isinstance(value, str) or any(character.isspace() for character in value):
        return False
    try:
        parsed = urlsplit(value)
        return (
            parsed.scheme in ("http", "https")
            and bool(parsed.hostname)
            and parsed.port != 0
            and parsed.username is None
            and parsed.password is None
            and parsed.path in ("", "/")
            and not parsed.query
            and not parsed.fragment
        )
    except ValueError:
        return False


def revoke(args: Mapping[str, Any], view: View) -> list[Change]:
    """Снимает привязку инженера: его токен больше не действует; без привязки ничего не меняет."""
    engineer_id = str(args.get("engineer_id", ""))
    identity = link_id(view.day.day_id, engineer_id)
    return [Delete(DeviceLink, identity)] if view.get(DeviceLink, identity) else []


def link_id(day_id: str, engineer_id: str) -> str:
    """Однозначный ключ привязки инженера к дню."""
    return json.dumps([day_id, engineer_id], ensure_ascii=False, separators=(",", ":"))


def me(args: Mapping[str, Any], view: View) -> Me:
    """Инженер устройства из токена запроса."""
    if view.actor.kind != DEVICE or view.actor.subject is None:
        raise ValueError(message(PLUGIN, "token.missing"))
    if view.day.day_id and not still_linked(view.actor, view):
        raise ValueError(message(PLUGIN, "token.missing"))
    return Me(engineer_id=view.actor.subject)


def presence(args: Mapping[str, Any], view: View) -> list[Presence]:
    """Инженеры дня по id с последним фактом с поля не позже часов вида."""
    now = view.day.at_s
    facts = [fact for kind in (PositionFact, StatusFact) for fact in view.all(kind) if fact.at_s <= now]
    last = {fact.engineer_id: fact for fact in sorted(facts, key=lambda fact: fact.at_s)}
    linked = {item.engineer_id for item in view.all(DeviceLink) if item.day_id == view.day.day_id}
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


def resolve_device(folder: Path, token: str, view: View) -> Actor | None:
    """Лицо устройства по хешу токена и HMAC текущего секрета, сравнение за постоянное время; иначе None."""
    digest = sha256(token).encode()
    links = view.all(DeviceLink)
    found = next((item for item in links if hmac.compare_digest(item.token_sha256.encode(), digest)), None)
    secret = secret_of(Settings.model_validate(view.settings), folder) if found else None
    if found is None or secret is None:
        return None
    if not found.day_id or not found.engineer_id or found.id != link_id(found.day_id, found.engineer_id):
        return None
    if not hmac.compare_digest(token_for(secret, found.id, found.device_id).encode(), token.encode()):
        return None
    return Actor(kind=DEVICE, id=found.device_id, subject=found.engineer_id)


def own_engineer_only(moment: Moment, view: View) -> Block | None:
    """before:command и before:import: устройство живой привязки шлёт команды поля за своего инженера и его экипаж."""
    call = moment.command
    if view.actor.kind != DEVICE:
        return None
    if not still_linked(view.actor, view):
        return Block(message(PLUGIN, "token.missing"))
    if call is not None and call.name in (UNDO, REDO):
        return None
    if call is None or call.name not in FIELD_COMMANDS:
        return Block(message(PLUGIN, "token.command"))
    named = engineers_named(call.args)
    if call.name == TRACKER and set(named) <= crew_of(view.actor, view):
        return None
    if acts_for(view.actor, named):
        return None
    return Block(message(PLUGIN, "token.other-engineer"))


def still_linked(actor: Actor, view: View) -> bool:
    """Привязка инженера устройства та же, по которой база впустила запрос: её не сняли и не выдали заново."""
    found = view.get(DeviceLink, link_id(view.day.day_id, actor.subject or ""))
    return found is not None and found.device_id == actor.id


def crew_of(actor: Actor, view: View) -> set[str | None]:
    """Инженер устройства и экипаж его машины парка: трекер пишет факты только им, пустой ответ никого не называет."""
    own = view.get(Engineer, actor.subject or "")
    vehicle = own.vehicle_id if own else None
    crew = {engineer.id for engineer in view.all(Engineer) if vehicle and engineer.vehicle_id == vehicle}
    return {actor.subject} | crew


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


def secret_of(settings: Settings, folder: Path) -> bytes | None:
    """Секрет деплойера не короче MIN_SECRET символов, а без него файл в папке кэша при каждом вызове; иначе None."""
    configured = settings.secret.get_secret_value()
    if configured:
        return configured.encode() if len(configured) >= MIN_SECRET else None
    try:
        secret = stored_secret(folder)
    except OSError as error:
        LOG.warning("engineer-link: no token secret in %s: %s", folder, error.strerror)
        return None
    if len(secret) < MIN_SECRET:
        LOG.warning("engineer-link: token secret %s is shorter than %d bytes", folder / SECRET_FILE, MIN_SECRET)
        return None
    return secret


def stored_secret(folder: Path) -> bytes:
    """Локальный ключ на 32 байта. На Windows права проверяются через DACL."""
    path = folder / SECRET_FILE
    if not path.exists():
        folder.mkdir(parents=True, exist_ok=True)
        secret = secrets.token_bytes(MIN_SECRET)
        draft = folder / f".{SECRET_FILE}.{secrets.token_hex(8)}"
        try:
            written(draft, secret)
            published(draft, path, secret)
        finally:
            draft.unlink(missing_ok=True)
    if os.name == "nt":
        from .windows_secret import descriptor

        with os.fdopen(descriptor(path, create=False), "rb") as stream:
            return stream.read()
    secret = path.read_bytes()
    if path.stat().st_mode & 0o077:
        closed(path)
    return secret


def closed(path: Path) -> None:
    """Права файла сужаются до 0600 с предупреждением; не сужаются: одно предупреждение на файл за процесс."""
    with suppress(OSError):
        path.chmod(0o600)
    if path.stat().st_mode & 0o077:
        left_open(path)
    else:
        LOG.warning("engineer-link: token secret %s was readable by other users, its mode is now 0600", path)


@cache
def left_open(path: Path) -> None:
    """Одно предупреждение на файл: права не сужаются, секрет могут прочитать другие пользователи."""
    LOG.warning("engineer-link: token secret %s is readable by other users and its mode cannot be set to 0600", path)


def published(draft: Path, path: Path, secret: bytes) -> None:
    """Черновик атомарно становится path; без жёстких ссылок path пишется сразу; path уже есть: остаётся он."""
    try:
        os.link(draft, path)
    except FileExistsError:
        pass
    except OSError:
        with suppress(FileExistsError):
            written(path, secret)


def written(path: Path, secret: bytes) -> None:
    """Новый файл path с правами 0600 и секретом на диске; path уже есть: FileExistsError; сбой записи: path удаляется."""
    if os.name == "nt":
        from .windows_secret import descriptor as open_private

        descriptor = open_private(path, create=True)
    else:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(secret)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def token_for(secret: bytes, identity: str, device_id: str) -> str:
    """Токен устройства: HMAC-SHA256 секрета по дню, инженеру и устройству."""
    return hmac.new(secret, f"{identity}:{device_id}".encode(), hashlib.sha256).hexdigest()


def sha256(token: str) -> str:
    """Хеш токена для хранения."""
    return hashlib.sha256(token.encode()).hexdigest()
