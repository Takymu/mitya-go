"""Манифест плагина и его проверка до загрузки."""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from typing import Any

from pydantic import BaseModel, Field

from planner.kernel import CONTRACT_VERSION, FROZEN, KERNEL
from planner.kernel.messages import Message, message
from planner.kernel.vocabulary import FEATURES, Supports

KERNEL_CAPABILITIES = frozenset({"instance"})
ENTITY_KINDS = frozenset({"day", "order", "engineer", "vehicle"})

PLUGIN_ID = re.compile(r"[a-z][a-z0-9]*(-[a-z0-9]+)*")
SEMVER = re.compile(r"\d+\.\d+\.\d+")
CAPABILITY = re.compile(r"[a-z][a-z0-9-]*(:[a-z0-9-]+)?")
CONTRACT = re.compile(r"(\d+)\.(\d+)")


class QuerySpec(BaseModel):
    """Запрос между плагинами: версия и JSON Schema аргументов и ответа; база сверяет с моделями Query."""

    model_config = FROZEN

    version: int = Field(default=1, ge=1)
    args: dict[str, Any]
    answer: dict[str, Any]


class Manifest(BaseModel):
    """Манифест: способности, пункты словаря, схемы настроек и запросов, поля данных, переводы, необратимые команды."""

    model_config = FROZEN

    id: str
    version: str
    contract: str
    provides: tuple[str, ...] = ()
    requires: tuple[str, ...] = ()
    optional: tuple[str, ...] = ()
    uses: tuple[str, ...] = ()
    supports: Supports | None = None
    settings: dict[str, Any] = {"type": "object", "properties": {}, "additionalProperties": False}
    fields: dict[str, dict[str, dict[str, Any]]] = {}
    i18n: str = ""
    frontend: bool = False
    queries: dict[str, QuerySpec] = {}
    irreversible: tuple[str, ...] = ()


class PluginStatus(BaseModel):
    """Строка страницы "Плагины": манифест, включён ли, причины выключения и кто дал каждую требуемую способность."""

    model_config = FROZEN

    manifest: Manifest
    enabled: bool
    reasons: tuple[Message, ...] = ()
    providers: dict[str, str] = {}


def validate_manifest(manifest: Manifest) -> tuple[Message, ...]:
    """Все проблемы манифеста; пустой кортеж значит, что манифест годен."""
    return (
        *_identity_problems(manifest),
        *_capability_problems(manifest),
        *_vocabulary_problems(manifest),
        *_settings_problems(manifest.settings),
        *(message(KERNEL, "manifest.fields", kind=kind) for kind in sorted(set(manifest.fields) - ENTITY_KINDS)),
    )


def _identity_problems(manifest: Manifest) -> Iterator[Message]:
    if not PLUGIN_ID.fullmatch(manifest.id) or manifest.id == KERNEL:
        yield message(KERNEL, "manifest.id", id=manifest.id)
    if not SEMVER.fullmatch(manifest.version):
        yield message(KERNEL, "manifest.version", version=manifest.version)
    if not _fits_contract(manifest.contract):
        yield message(KERNEL, "manifest.contract", contract=manifest.contract, kernel=CONTRACT_VERSION)
    if manifest.i18n not in ("", manifest.id):
        yield message(KERNEL, "manifest.namespace", namespace=manifest.i18n)


def _capability_problems(manifest: Manifest) -> Iterator[Message]:
    for name in (*manifest.provides, *manifest.requires, *manifest.optional):
        if not CAPABILITY.fullmatch(name):
            yield message(KERNEL, "manifest.capability", name=name)
    provided = set(manifest.provides)
    for name in sorted(provided & (set(manifest.requires) | set(manifest.optional))):
        yield message(KERNEL, "manifest.self-requirement", name=name)
    for name in sorted(set(manifest.requires) & set(manifest.optional)):
        yield message(KERNEL, "manifest.required-and-optional", name=name)


def _vocabulary_problems(manifest: Manifest) -> Iterator[Message]:
    supported = sorted(manifest.supports.features) if manifest.supports else []
    for feature in (*manifest.uses, *supported):
        if feature not in FEATURES:
            yield message(KERNEL, "manifest.feature", feature=feature)
    if ("engine" in manifest.provides) != (manifest.supports is not None):
        yield message(KERNEL, "manifest.supports")


def _settings_problems(schema: Mapping[str, Any]) -> Iterator[Message]:
    properties = schema.get("properties")
    if schema.get("type") != "object" or not isinstance(properties, dict):
        yield message(KERNEL, "manifest.settings")
        return
    if schema.get("additionalProperties") is not False:
        yield message(KERNEL, "manifest.settings-open")
    for name, spec in properties.items():
        if not isinstance(spec, dict) or "default" not in spec:
            yield message(KERNEL, "manifest.setting-default", name=name)


def _fits_contract(contract: str) -> bool:
    found = CONTRACT.fullmatch(contract)
    major, minor = CONTRACT_VERSION.split(".")
    return found is not None and found[1] == major and int(found[2]) <= int(minor)
