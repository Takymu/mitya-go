"""HTTP базы (Б5b): команды, запросы, intake, операции, плагины и словари; app монтирует его при интеграции."""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Mapping
from dataclasses import replace
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, Request, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field, ValidationError

from planner.kernel import FROZEN, KERNEL
from planner.kernel.api import UPLOAD_NAME
from planner.kernel.changes import Actor, CommandCall, Committed, Conflict
from planner.kernel.editor import Notification, Operation
from planner.kernel.manifest import PluginStatus
from planner.kernel.messages import message
from planner.kernel.records import Plan
from planner.kernel.runtime import commands, read
from planner.kernel.runtime.commands import EMPTY_DAY, MAX_BODY_BYTES, Operations, Rejected
from planner.kernel.runtime.loader import Registry, dictionaries
from planner.kernel.runtime.view import Runtime, open_view
from planner.kernel.settings import VariantParams, merge_layers
from planner.kernel.vocabulary import DAY_MIN

MEGABYTE = 1024 * 1024
MAX_UPLOAD_BYTES = 64 * MEGABYTE
MAX_UPLOAD_TOTAL = 4 * MAX_UPLOAD_BYTES
MAX_UPLOAD_FILES = 16
DEVICE = "device"
MISSING = frozenset({f"{KERNEL}.day.missing", f"{KERNEL}.plan.missing", f"{KERNEL}.export.unknown", f"{KERNEL}.export.plan-missing"})


class _QueryRouting(BaseModel):
    """Общие поля маршрутизации запроса до вызова обработчика плагина или базы."""

    model_config = FROZEN

    day_id: str | None = Field(default=None, min_length=1)
    plan_id: str | None = Field(default=None, min_length=1)
    at: int | None = Field(default=None, strict=True, ge=0, lt=DAY_MIN)


def router(runtime: Runtime, operations: Operations) -> APIRouter:
    """APIRouter под /api с обработчиками ниже: Conflict 409, Rejected 422, без лица 401, тело больше 1 МБ 413."""
    api = APIRouter(prefix="/api")

    @api.post("/commands")
    async def command_route(request: Request):
        return await post_command(runtime, request)

    @api.post("/queries/{name}")
    async def query_route(name: str, request: Request):
        return await _on_disk(post_query, runtime, name, _json(await _body(request)), request)

    @api.get("/exports/{name}")
    async def export_route(
        name: str,
        request: Request,
        day_id: str | None = None,
        plan_id: str | None = None,
        at: int | None = None,
        lang: str = "ru",
    ):
        given = {"day_id": day_id, "plan_id": plan_id, "at": at}
        args = {key: value for key, value in given.items() if value is not None}
        return await _on_disk(get_export, runtime, name, args, lang, request)

    @api.post("/intake/{name}")
    async def intake_route(name: str, request: Request, day_id: str | None = None):
        return await post_intake(runtime, name, request, day_id)

    @api.post("/operations/{name}")
    async def operation_route(name: str, request: Request):
        call = _call(await _body(request))
        return await _on_disk(post_operation, operations, name, call, _acting(runtime, request))

    @api.post("/imports/{key}")
    async def import_route(key: str, request: Request, day_id: str | None = None):
        actor = request_actor(runtime, request)
        files = await _uploads(request)
        return await _on_disk(post_import, operations, key, files, day_id, actor)

    @api.get("/operations/{operation_id}")
    def operation_state_route(operation_id: str):
        return get_operation(operations, operation_id)

    @api.post("/operations/{operation_id}/cancel")
    def cancel_route(operation_id: str, variant_index: int | None = Query(default=None, ge=1, le=commands.MAX_VARIANTS)):
        return cancel_operation(operations, operation_id, variant_index)

    @api.get("/notifications")
    def notifications_route(since: str = ""):
        return get_notifications(operations, since)

    @api.get("/plugins")
    def plugins_route(plan_id: str | None = None):
        return get_plugins(runtime, plan_id)

    @api.get("/i18n/{lang}")
    def i18n_route(lang: str, plan_id: str | None = None):
        return get_i18n(runtime, lang, plan_id)

    return api


async def _on_disk(work: Callable[..., Any], *args: Any) -> Any:
    """work в пуле потоков; сбой чтения или записи диска это 503 с kernel.store.failed."""
    try:
        return await run_in_threadpool(work, *args)
    except OSError as error:
        raise HTTPException(status_code=503, detail=jsonable_encoder(message(KERNEL, "store.failed"))) from error


def _acting(runtime: Runtime, request: Request) -> Request:
    """Копия запроса с лицом в request.state.actor для обработчиков операций, у которых нет runtime."""
    return Request({**request.scope, "state": {"actor": request_actor(runtime, request)}}, request.receive)


def request_actor(runtime: Runtime, request: Request) -> Actor:
    """Токен из Authorization: Bearer и сессия из X-Session в commands.resolve_actor; лица нет: 401."""
    token = request.headers.get("authorization", "").removeprefix("Bearer ").strip() or None
    view = open_view(runtime, Actor(kind="kernel", id=KERNEL), EMPTY_DAY, merge_layers((runtime.deployer,)))
    actor = commands.resolve_actor(view, token, request.headers.get("x-session", ""))
    if actor is None:
        raise HTTPException(status_code=401, detail=jsonable_encoder(message(KERNEL, "actor.unknown")))
    return actor


async def post_command(runtime: Runtime, request: Request) -> Committed:
    """POST /api/commands: тело CommandCall не больше 1 МБ в commands.execute."""
    call = _call(await _body(request))
    runtime = replace(runtime, base_url=str(request.base_url))
    return _answer(await _on_disk(commands.execute, runtime, call, request_actor(runtime, request)))


def post_query(runtime: Runtime, name: str, args: dict[str, Any], request: Request) -> Any:
    """POST /api/queries/{name}: запрос ядра из read.QUERIES через read.answer, иначе commands.ask."""
    actor = request_actor(runtime, request)
    if name not in read.QUERIES:
        try:
            _QueryRouting.model_validate({key: args[key] for key in commands.ROUTING if key in args})
        except ValidationError as error:
            raise _invalid(error) from error
        return _answer(commands.ask(runtime, name, args, actor))
    try:
        read.QUERIES[name].args.model_validate(args)
    except ValidationError as error:
        raise _invalid(error) from error
    return _answer(_found_or_404(read.answer(runtime, actor, name, args)))


def get_export(runtime: Runtime, name: str, args: dict[str, Any], lang: str, request: Request) -> Response:
    """GET /api/exports/{name}?day_id=&plan_id=&at=&lang=: файл вложением; нет выгрузки, дня или плана 404."""
    answer = _answer(_found_or_404(commands.export(runtime, name, args, request_actor(runtime, request), lang)))
    disposition = f"attachment; filename*=UTF-8''{quote(answer.filename, safe='')}"
    return Response(answer.content, media_type=answer.media_type, headers={"Content-Disposition": disposition})


def _found_or_404(answer: Any) -> Any:
    """Отказ с первой причиной из MISSING это 404 с этой причиной, остальное как есть."""
    if isinstance(answer, Rejected) and answer.reasons and answer.reasons[0].key in MISSING:
        raise HTTPException(status_code=404, detail=jsonable_encoder(answer.reasons[0]))
    return answer


async def post_intake(runtime: Runtime, name: str, request: Request, day_id: str | None = None) -> Committed:
    """POST /api/intake/{name}: сырое тело до 1 МБ и заголовки устройства в commands.intake; не устройство 401."""
    body = await _body(request)
    actor = request_actor(runtime, request)
    if actor.kind != DEVICE:
        raise HTTPException(status_code=401, detail=jsonable_encoder(message(KERNEL, "actor.unknown")))
    return _answer(await _on_disk(commands.intake, runtime, name, body, dict(request.headers), actor, day_id))


def post_operation(operations: Operations, name: str, call: CommandCall, request: Request) -> Operation:
    """POST /api/operations/{name}: Operations.start с CommandCall запроса под именем name; ошибка схемы args 422."""
    try:
        return _answer(operations.start(call.model_copy(update={"name": name}), request.state.actor))
    except ValidationError as error:
        raise _invalid(error, "args") from error


def post_import(
    operations: Operations, key: str, files: list[UploadFile], day_id: str | None, actor: Actor
) -> Operation:
    """POST /api/imports/{key}: Operations.start_import с файлами по имени; файл больше 64 МБ это 413."""
    names = [file.filename or "" for file in files]
    wrong = next((name for name in names if not UPLOAD_NAME.fullmatch(name) or names.count(name) > 1), None)
    if wrong is not None:
        raise HTTPException(status_code=422, detail=jsonable_encoder(message(KERNEL, "upload.name", name=wrong)))
    contents = {name: file.file.read(MAX_UPLOAD_BYTES + 1) for name, file in zip(names, files, strict=True)}
    if any(len(content) > MAX_UPLOAD_BYTES for content in contents.values()):
        raise _too_large(MAX_UPLOAD_BYTES)
    return _answer(operations.start_import(key, contents, actor, day_id))


async def _uploads(request: Request) -> list[UploadFile]:
    """Файлы формы под полем files; весь запрос не больше MAX_UPLOAD_TOTAL ещё до разбора, иначе 413."""
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_UPLOAD_TOTAL:
        raise _too_large(MAX_UPLOAD_TOTAL)
    received = 0

    async def receive() -> dict[str, Any]:
        nonlocal received
        chunk = await request.receive()
        received += len(chunk.get("body", b""))
        if received > MAX_UPLOAD_TOTAL:
            raise _too_large(MAX_UPLOAD_TOTAL)
        return chunk

    form = await Request(request.scope, receive).form(max_files=MAX_UPLOAD_FILES)
    return [item for item in form.getlist("files") if not isinstance(item, str)]


def get_operation(operations: Operations, operation_id: str) -> Operation:
    """GET /api/operations/{operation_id}: состояние операции, нет такой 404."""
    return _found(operations.get(operation_id), operation_id)


def cancel_operation(operations: Operations, operation_id: str, variant_index: int | None = None) -> Operation:
    """POST /api/operations/{operation_id}/cancel: Operations.cancel, нет такой 404."""
    return _found(operations.cancel(operation_id, variant_index), operation_id)


def get_notifications(operations: Operations, since: str = "") -> list[Notification]:
    """GET /api/notifications?since=: Operations.notifications."""
    return list(operations.notifications(since))


def _found(operation: Operation | None, operation_id: str) -> Operation:
    """Операция или 404 с kernel.operation.missing."""
    if operation is None:
        detail = message(KERNEL, "operation.missing", operation=operation_id)
        raise HTTPException(status_code=404, detail=jsonable_encoder(detail))
    return operation


def get_plugins(runtime: Runtime, plan_id: str | None = None) -> list[PluginStatus]:
    """GET /api/plugins?plan_id=: статусы реестра набора плагинов плана или слоя деплойера, в порядке конфига."""
    registry = runtime.registry(_params(runtime, plan_id).plugins)
    return [registry.statuses[plugin_id] for plugin_id in registry.plugins if plugin_id in registry.statuses]


def get_i18n(runtime: Runtime, lang: str, plan_id: str | None = None) -> dict[str, dict[str, str]]:
    """GET /api/i18n/{lang}?plan_id=: словари kernel и включённых плагинов, у выключенных только title и description."""
    registry = runtime.registry(_params(runtime, plan_id).plugins)
    words = dict(dictionaries(registry, lang))
    for status in registry.statuses.values():
        if not status.enabled:
            words |= _disabled_texts(registry, status, lang)
    return {namespace: _shown(texts, registry.statuses.get(namespace)) for namespace, texts in words.items()}


def _disabled_texts(registry: Registry, status: PluginStatus, lang: str) -> Mapping[str, Mapping[str, str]]:
    """Словарь выключенного плагина; битый (kernel.plugin.i18n) пропускается и не роняет остальные."""
    shown = replace(registry, statuses={status.manifest.id: status.model_copy(update={"enabled": True})})
    try:
        words = dictionaries(shown, lang)
    except (OSError, ValueError):
        return {}
    return {namespace: texts for namespace, texts in words.items() if namespace != KERNEL}


def _shown(texts: Mapping[str, str], status: PluginStatus | None) -> dict[str, str]:
    """Весь словарь kernel и включённого плагина; выключенного плагина страница "Плагины" только называет."""
    if status is None or status.enabled:
        return dict(texts)
    return {key: texts[key] for key in ("title", "description") if key in texts}


def _params(runtime: Runtime, plan_id: str | None) -> VariantParams:
    """Параметры плана plan_id, иначе слоя деплойера; нет плана 404."""
    if plan_id is None:
        return merge_layers((runtime.deployer,))
    plans = (runtime.store.records(day.id).get(Plan, plan_id) for day in runtime.store.days())
    plan = next((plan for plan in plans if plan), None)
    if plan is None:
        raise HTTPException(status_code=404, detail=jsonable_encoder(message(KERNEL, "plan.missing", plan=plan_id)))
    return plan.params


async def _body(request: Request) -> bytes:
    """Тело не больше MAX_BODY_BYTES до разбора: по Content-Length и по прочитанному, иначе 413."""
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_BODY_BYTES:
        raise _too_large()
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY_BYTES:
            raise _too_large()
    return bytes(body)


def _too_large(limit: int = MAX_BODY_BYTES) -> HTTPException:
    """413 с kernel.body.too-large и пределом limit в мегабайтах."""
    detail = message(KERNEL, "body.too-large", max_mb=limit // MEGABYTE)
    return HTTPException(status_code=413, detail=jsonable_encoder(detail))


def _json(body: bytes) -> dict[str, Any]:
    """Объект JSON из тела, иначе 422 kernel.request.invalid без полей."""
    try:
        value = json.loads(body or b"{}")
    except ValueError:
        value = None
    if not isinstance(value, dict):
        raise HTTPException(status_code=422, detail=jsonable_encoder(message(KERNEL, "request.invalid", fields=())))
    return value


def _call(body: bytes) -> CommandCall:
    """CommandCall из тела; ошибка схемы 422."""
    try:
        return CommandCall.model_validate_json(body)
    except ValidationError as error:
        raise _invalid(error) from error


def _invalid(error: ValidationError, *root: str) -> HTTPException:
    """422 с kernel.request.invalid и путями полей от тела запроса (root) вместо сырого списка pydantic."""
    paths = (".".join(map(str, (*root, *item["loc"]))) for item in error.errors() if item["loc"])
    fields = tuple(dict.fromkeys(paths))
    return HTTPException(status_code=422, detail=jsonable_encoder(message(KERNEL, "request.invalid", fields=fields)))


def _answer(answer: Any) -> Any:
    """Conflict в 409, Rejected в 422 с сообщениями, остальное как есть."""
    if isinstance(answer, Conflict):
        raise HTTPException(status_code=409, detail=_finite(jsonable_encoder(answer)))
    if isinstance(answer, Rejected):
        raise HTTPException(status_code=422, detail=_finite(jsonable_encoder(answer)))
    return answer


def _finite(value: Any) -> Any:
    """JSON без NaN и бесконечностей: такие числа идут строкой "nan", "inf", "-inf"."""
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {key: _finite(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_finite(item) for item in value]
    return value
