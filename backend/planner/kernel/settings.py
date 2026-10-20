"""Слои настроек и параметры варианта плана: набор плагинов и их настройки."""

from __future__ import annotations

import copy
from collections.abc import Collection, Iterable, Mapping
from types import MappingProxyType
from typing import Any, Literal

from pydantic import BaseModel, Field

from planner.kernel import FROZEN
from planner.kernel.vocabulary import DAY_MIN, MAX_SEED

LAYERS = ("default", "deployer", "folder", "plan", "personal")
GUARDING = ("default", "deployer")
DEPLOYER_ONLY = {"x-layer": "deployer"}


class Layer(BaseModel):
    """Один слой: список плагинов (None значит не задан), обязательные плагины деплойера и настройки."""

    model_config = FROZEN

    name: Literal["default", "deployer", "folder", "plan", "personal"]
    plugins: tuple[str, ...] | None = None
    required: tuple[str, ...] = ()
    settings: dict[str, dict[str, Any]] = {}


class VariantParams(BaseModel):
    """Параметры варианта плана: включённые плагины в порядке конфига и действующие настройки."""

    model_config = FROZEN

    plugins: tuple[str, ...] = ()
    settings: dict[str, dict[str, Any]] = {}


Merge = Literal["bounded", "weighted"]


class KernelSettings(BaseModel):
    """Настройки пространства kernel: движок, порядок ярусов и их слияние (только деплойер), поиск, план с нуля."""

    model_config = FROZEN

    engine: str | None = None
    tiers: tuple[str, ...] = Field(default=("main",), json_schema_extra=DEPLOYER_ONLY)
    tier_merges: dict[str, Merge] = Field(default={}, json_schema_extra=DEPLOYER_ONLY)
    from_scratch: bool = False
    time_limit_s: int = Field(default=20, ge=1, le=600)
    no_improve_s: int = Field(default=6, ge=1, le=600)
    seed: int = Field(default=42, ge=0, le=MAX_SEED)
    drift_min: int = Field(default=15, ge=1, le=DAY_MIN, json_schema_extra=DEPLOYER_ONLY)
    drift_cooldown_min: int = Field(default=10, ge=0, le=DAY_MIN, json_schema_extra=DEPLOYER_ONLY)


def schema_defaults(schema: Mapping[str, Any]) -> dict[str, Any]:
    """Умолчания верхнего уровня из JSON Schema настроек: из них собирается слой default."""
    return {name: spec["default"] for name, spec in schema.get("properties", {}).items() if "default" in spec}


def deployer_keys(schema: Mapping[str, Any]) -> frozenset[str]:
    """Ключи с пометкой DEPLOYER_ONLY: их задают только слои default и deployer, в параметры плана они не входят."""
    return frozenset(name for name, spec in schema.get("properties", {}).items() if spec.get("x-layer") == "deployer")


def merge_layers(
    layers: Iterable[Layer], locked: Mapping[str, Collection[str]] = MappingProxyType({})
) -> VariantParams:
    """Слои по порядку LAYERS: позже лежащий заменяет ключ и список плагинов, кроме required деплойера; без locked."""
    plugins: tuple[str, ...] = ()
    required: tuple[str, ...] = ()
    settings: dict[str, dict[str, Any]] = {}
    for layer in sorted(layers, key=lambda item: LAYERS.index(item.name)):
        if layer.plugins is not None:
            plugins = layer.plugins
        if layer.name in GUARDING:
            required += layer.required
        for namespace, values in layer.settings.items():
            kept = {key: value for key, value in values.items() if key not in locked.get(namespace, ())}
            settings.setdefault(namespace, {}).update(kept)
    guards = tuple(dict.fromkeys(name for name in required if name not in plugins))
    return VariantParams(plugins=plugins + guards, settings=copy.deepcopy(settings))
