"""HTTP базы (Б5b): команды, запросы, intake, операции, плагины и словари; app монтирует его при интеграции."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request, UploadFile

from planner.kernel.changes import Actor, CommandCall, Committed
from planner.kernel.editor import Notification, Operation
from planner.kernel.manifest import PluginStatus
from planner.kernel.runtime.commands import Operations
from planner.kernel.runtime.view import Runtime


def router(runtime: Runtime, operations: Operations) -> APIRouter:
    """APIRouter под /api с обработчиками ниже: Conflict 409, Rejected 422, без лица 401, тело больше 1 МБ 413."""
    raise NotImplementedError


def request_actor(runtime: Runtime, request: Request) -> Actor:
    """Токен из Authorization: Bearer и сессия из X-Session в commands.resolve_actor; лица нет: 401."""
    raise NotImplementedError


async def post_command(runtime: Runtime, request: Request) -> Committed:
    """POST /api/commands: тело CommandCall не больше 1 МБ в commands.execute."""
    raise NotImplementedError


def post_query(runtime: Runtime, name: str, args: dict[str, Any], request: Request) -> Any:
    """POST /api/queries/{name}: commands.ask, ответ JSON обработчика."""
    raise NotImplementedError


async def post_intake(runtime: Runtime, name: str, request: Request) -> Committed:
    """POST /api/intake/{name}: сырое тело до 1 МБ и заголовки в commands.intake."""
    raise NotImplementedError


def post_operation(operations: Operations, name: str, call: CommandCall, request: Request) -> Operation:
    """POST /api/operations/{name}: Operations.start с аргументами и днём из CommandCall."""
    raise NotImplementedError


def post_import(
    operations: Operations, key: str, files: list[UploadFile], day_id: str | None, request: Request
) -> Operation:
    """POST /api/imports/{key}: Operations.start_import с файлами по имени."""
    raise NotImplementedError


def get_operation(operations: Operations, operation_id: str) -> Operation:
    """GET /api/operations/{operation_id}: состояние операции, нет такой 404."""
    raise NotImplementedError


def cancel_operation(operations: Operations, operation_id: str) -> Operation:
    """POST /api/operations/{operation_id}/cancel: Operations.cancel, нет такой 404."""
    raise NotImplementedError


def get_notifications(operations: Operations, since: str = "") -> list[Notification]:
    """GET /api/notifications?since=: Operations.notifications."""
    raise NotImplementedError


def get_plugins(runtime: Runtime, plan_id: str | None = None) -> list[PluginStatus]:
    """GET /api/plugins?plan_id=: статусы реестра набора плагинов плана или слоя деплойера, в порядке конфига."""
    raise NotImplementedError


def get_i18n(runtime: Runtime, lang: str, plan_id: str | None = None) -> dict[str, dict[str, str]]:
    """GET /api/i18n/{lang}?plan_id=: loader.dictionaries включённых плагинов одной конечной точкой."""
    raise NotImplementedError
