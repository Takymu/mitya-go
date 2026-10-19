"""HTTP базы (Б5b): команды, запросы, intake, операции, плагины и словари; app монтирует его при интеграции."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.encoders import jsonable_encoder
from pydantic import ValidationError

from planner.kernel import KERNEL
from planner.kernel.api import FILE_NAME
from planner.kernel.changes import Actor, CommandCall, Committed, Conflict
from planner.kernel.editor import Notification, Operation
from planner.kernel.manifest import PluginStatus
from planner.kernel.messages import message
from planner.kernel.records import Plan
from planner.kernel.runtime import commands
from planner.kernel.runtime.commands import EMPTY_DAY, MAX_BODY_BYTES, Operations, Rejected
from planner.kernel.runtime.loader import dictionaries
from planner.kernel.runtime.view import Runtime, open_view
from planner.kernel.settings import VariantParams, merge_layers

MEGABYTE = 1024 * 1024
MAX_UPLOAD_BYTES = 64 * MEGABYTE
MAX_UPLOAD_TOTAL = 4 * MAX_UPLOAD_BYTES
MAX_UPLOAD_FILES = 16


def router(runtime: Runtime, operations: Operations) -> APIRouter:
    """APIRouter под /api с обработчиками ниже: Conflict 409, Rejected 422, без лица 401, тело больше 1 МБ 413."""
    api = APIRouter(prefix="/api")

    @api.post("/commands")
    async def command_route(request: Request):
        return await post_command(runtime, request)

    @api.post("/queries/{name}")
    async def query_route(name: str, request: Request):
        return await run_in_threadpool(post_query, runtime, name, _json(await _body(request)), request)

    @api.post("/intake/{name}")
    async def intake_route(name: str, request: Request):
        return await post_intake(runtime, name, request)

    @api.post("/operations/{name}")
    async def operation_route(name: str, request: Request):
        call = _call(await _body(request))
        return post_operation(operations, name, call, _acting(runtime, request))

    @api.post("/imports/{key}")
    async def import_route(key: str, request: Request, day_id: str | None = None):
        actor = request_actor(runtime, request)
        files = await _uploads(request)
        return await run_in_threadpool(post_import, operations, key, files, day_id, actor)

    @api.get("/operations/{operation_id}")
    def operation_state_route(operation_id: str):
        return get_operation(operations, operation_id)

    @api.post("/operations/{operation_id}/cancel")
    def cancel_route(operation_id: str):
        return cancel_operation(operations, operation_id)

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
    return _answer(await run_in_threadpool(commands.execute, runtime, call, request_actor(runtime, request)))


def post_query(runtime: Runtime, name: str, args: dict[str, Any], request: Request) -> Any:
    """POST /api/queries/{name}: commands.ask, ответ JSON обработчика."""
    return _answer(commands.ask(runtime, name, args, request_actor(runtime, request)))


async def post_intake(runtime: Runtime, name: str, request: Request) -> Committed:
    """POST /api/intake/{name}: сырое тело до 1 МБ и заголовки в commands.intake."""
    body = await _body(request)
    actor = request_actor(runtime, request)
    return _answer(await run_in_threadpool(commands.intake, runtime, name, body, dict(request.headers), actor))


def post_operation(operations: Operations, name: str, call: CommandCall, request: Request) -> Operation:
    """POST /api/operations/{name}: Operations.start с CommandCall запроса под именем name."""
    return operations.start(call.model_copy(update={"name": name}), request.state.actor)


def post_import(
    operations: Operations, key: str, files: list[UploadFile], day_id: str | None, actor: Actor
) -> Operation:
    """POST /api/imports/{key}: Operations.start_import с файлами по имени; файл больше 64 МБ это 413."""
    names = [file.filename or "" for file in files]
    wrong = next((name for name in names if not FILE_NAME.fullmatch(name) or names.count(name) > 1), None)
    if wrong is not None:
        raise HTTPException(status_code=422, detail=jsonable_encoder(message(KERNEL, "upload.name", name=wrong)))
    contents = {name: file.file.read(MAX_UPLOAD_BYTES + 1) for name, file in zip(names, files, strict=True)}
    if any(len(content) > MAX_UPLOAD_BYTES for content in contents.values()):
        raise _too_large(MAX_UPLOAD_BYTES)
    return operations.start_import(key, contents, actor, day_id)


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


def cancel_operation(operations: Operations, operation_id: str) -> Operation:
    """POST /api/operations/{operation_id}/cancel: Operations.cancel, нет такой 404."""
    return _found(operations.cancel(operation_id), operation_id)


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
    """GET /api/i18n/{lang}?plan_id=: loader.dictionaries включённых плагинов одной конечной точкой."""
    words = dictionaries(runtime.registry(_params(runtime, plan_id).plugins), lang)
    return {namespace: dict(texts) for namespace, texts in words.items()}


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
    """Объект JSON из тела, иначе 422."""
    try:
        value = json.loads(body or b"{}")
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    if not isinstance(value, dict):
        raise HTTPException(status_code=422, detail="object expected")
    return value


def _call(body: bytes) -> CommandCall:
    """CommandCall из тела; ошибка схемы 422."""
    try:
        return CommandCall.model_validate_json(body)
    except ValidationError as error:
        raise HTTPException(status_code=422, detail=jsonable_encoder(error.errors(include_url=False))) from error


def _answer(answer: Any) -> Any:
    """Conflict в 409, Rejected в 422 с сообщениями, остальное как есть."""
    if isinstance(answer, Conflict):
        raise HTTPException(status_code=409, detail=jsonable_encoder(answer))
    if isinstance(answer, Rejected):
        raise HTTPException(status_code=422, detail=jsonable_encoder(answer))
    return answer
