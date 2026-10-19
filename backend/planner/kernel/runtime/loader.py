"""Загрузчик (Б2): модули по списку и entry point, манифесты, граф способностей, реестр по POINTS, настройки."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel

from planner.kernel.api import View
from planner.kernel.changes import Change
from planner.kernel.manifest import Manifest, PluginStatus
from planner.kernel.messages import Message
from planner.kernel.records import RecordType
from planner.kernel.runtime.store import Records
from planner.kernel.settings import KernelSettings, Layer, VariantParams
from planner.kernel.vocabulary import Supports

R = TypeVar("R")

ENTRY_POINT_GROUP = "planner.plugins"
PLUGIN_PACKAGE = "planner.plugins"


@dataclass(frozen=True)
class Contribution:
    """Вклад в точку или хук: плагин, ключ, полное имя `<plugin-id>.<key>` (у travel-time и arrival вид) и сам вклад."""

    plugin_id: str
    point: str
    key: str
    name: str
    value: Any


@dataclass(frozen=True)
class Loaded:
    """Плагин после register(api): модель Settings, api.settings, вклады, хуки и supports после set_supports."""

    manifest: Manifest
    model: type[BaseModel] | None
    settings: Mapping[str, Any]
    contributions: tuple[Contribution, ...] = ()
    hooks: tuple[Contribution, ...] = ()
    supports: Supports | None = None


@dataclass(frozen=True)
class Registry:
    """Реестр набора плагинов: статусы всех запрошенных, вклады включённых по точкам и хукам в порядке конфига."""

    plugins: tuple[str, ...]
    statuses: Mapping[str, PluginStatus]
    points: Mapping[str, tuple[Contribution, ...]]
    hooks: Mapping[str, tuple[Contribution, ...]]
    capabilities: Mapping[str, tuple[str, ...]]
    supports: Mapping[str, Supports]
    models: Mapping[str, type[BaseModel]]
    settings: Mapping[str, Mapping[str, Any]]

    def at(self, point: str, key: str | None = None) -> tuple[Contribution, ...]:
        """Вклады точки по порядку конфига; key отбирает ключ регистрации (вид транспорта, имя команды)."""
        raise NotImplementedError

    def named(self, point: str, name: str) -> Contribution | None:
        """Вклад точки с ключом по полному имени `<plugin-id>.<key>` или None."""
        raise NotImplementedError

    def provider(self, capability: str) -> str | None:
        """Первый по порядку конфига включённый поставщик способности; ключевая удовлетворяет требование без ключа."""
        raise NotImplementedError

    def record_types(self) -> tuple[RecordType, ...]:
        """Типы записей точки records у включённых плагинов."""
        raise NotImplementedError


class Scope(Protocol):
    """Вид для вклада плагина plugin_id: его настройки в варианте, остальное как у вызова."""

    def __call__(self, plugin_id: str) -> View: ...


def load(plugin_ids: Sequence[str], deployer: Layer | None, data_dir: Path, cache_root: Path) -> Registry:
    """Реестр: discover, validate_manifest, resolve, register, ключи ru и en (kernel.plugin.i18n); не падает."""
    raise NotImplementedError


def discover(plugin_ids: Sequence[str]) -> Mapping[str, ModuleType | Message]:
    """Модуль `planner.plugins.<pkg>` или entry point `planner.plugins` по id; нет модуля: kernel.plugin.missing."""
    raise NotImplementedError


def resolve(manifests: Sequence[Manifest]) -> tuple[PluginStatus, ...]:
    """Граф способностей по порядку конфига с KERNEL_CAPABILITIES; kernel.plugin.requires, kernel.field.conflict."""
    raise NotImplementedError


def register(module: ModuleType, settings: Mapping[str, Any], data_dir: Path, cache_dir: Path) -> Loaded | Message:
    """register(api): add без provides kernel.plugin.point, on вне HOOKS kernel.plugin.hook, Message из register."""
    raise NotImplementedError


def base_settings(manifest: Manifest, deployer: Layer | None) -> dict[str, Any]:
    """api.settings плагина: schema_defaults его схемы, поверх них слой deployer, с ключами DEPLOYER_ONLY."""
    raise NotImplementedError


def check_settings(manifest: Manifest, model: type[BaseModel] | None, values: Mapping[str, Any]) -> tuple[Message, ...]:
    """Значения моделью Settings плагина; нет модели при непустой схеме или отказ: kernel.plugin.settings (plugin)."""
    raise NotImplementedError


def check_params(registry: Registry, params: VariantParams) -> tuple[Message, ...]:
    """Параметры варианта: плагины включены, настройки проходят их Settings, пространство kernel KernelSettings."""
    raise NotImplementedError


def locked_keys(registry: Registry) -> Mapping[str, frozenset[str]]:
    """Ключи деплойера по пространствам (deployer_keys схем и KernelSettings) для merge_layers(locked)."""
    raise NotImplementedError


def plugin_settings(registry: Registry, params: VariantParams, plugin_id: str) -> Mapping[str, Any]:
    """view.settings: настройки плагина в варианте поверх его api.settings, ключи деплойера только из реестра."""
    raise NotImplementedError


def kernel_settings(registry: Registry, params: VariantParams) -> KernelSettings:
    """view.kernel: пространство kernel варианта поверх слоёв default и deployer."""
    raise NotImplementedError


def first(
    registry: Registry, point: str, scope: Scope, ask: Callable[[Any, View], R | None], key: str | None = None
) -> R | None:
    """Правило first: вклады точки по порядку конфига, первый ответ не None; ask получает вклад и вид его плагина."""
    raise NotImplementedError


def collect(
    registry: Registry, point: str, scope: Scope, ask: Callable[[Any, View], R], key: str | None = None
) -> tuple[tuple[str, R], ...]:
    """Правила collect и sum: ответы всех вкладов точки по порядку конфига с id плагина; сводит потребитель."""
    raise NotImplementedError


def foreign_changes(
    registry: Registry, plugin_id: str, changes: Sequence[Change], records: Records
) -> tuple[Message, ...]:
    """Чужая запись kernel.change.foreign, поле записи базы вне Manifest.fields плагина kernel.change.field."""
    raise NotImplementedError


def dictionaries(registry: Registry, lang: str) -> Mapping[str, Mapping[str, str]]:
    """Переводы kernel и включённых плагинов на языке lang: пространство -> ключ -> шаблон ICU MessageFormat."""
    raise NotImplementedError
