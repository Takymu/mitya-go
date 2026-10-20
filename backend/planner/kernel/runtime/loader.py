"""Загрузчик (Б2): модули по списку и entry point, манифесты, граф способностей, реестр по POINTS, настройки."""

from __future__ import annotations

import copy
import importlib
import itertools
import json
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache
from importlib.metadata import entry_points
from pathlib import Path
from types import MappingProxyType, ModuleType
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from planner.kernel import CONTRACT_VERSION, KERNEL
from planner.kernel.api import HOOKS, POINTS, Hook, Query, View, query_spec
from planner.kernel.changes import Change, Put
from planner.kernel.manifest import (
    ENTITY_KINDS,
    KERNEL_CAPABILITIES,
    PLUGIN_ID,
    Manifest,
    PluginStatus,
    validate_manifest,
)
from planner.kernel.messages import Message, message
from planner.kernel.records import RECORD_KINDS, RecordType
from planner.kernel.runtime.store import Records
from planner.kernel.settings import KernelSettings, Layer, VariantParams, deployer_keys, schema_defaults
from planner.kernel.vocabulary import Supports

R = TypeVar("R")
T = TypeVar("T")

ENTRY_POINT_GROUP = "planner.plugins"
PLUGIN_PACKAGE = "planner.plugins"
MODE_KEYED = frozenset({"travel-time", "arrival"})
CAPABILITY_POINTS = frozenset({"start-point", "travel-time", "duration", "arrival", "engine"})
ENTITIES: Mapping[type, str] = MappingProxyType({RECORD_KINDS[entity]: entity for entity in ENTITY_KINDS})
ABSENT = object()
LANGS = ("ru", "en")
KERNEL_I18N = Path(__file__).parents[1] / "i18n"
DEPLOYER_FILE = Path(__file__).with_name("deployer.json")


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
    """Реестр набора плагинов: статусы всех запрошенных, вклады включённых по точкам и хукам, стражи деплойера."""

    plugins: tuple[str, ...]
    statuses: Mapping[str, PluginStatus]
    points: Mapping[str, tuple[Contribution, ...]]
    hooks: Mapping[str, tuple[Contribution, ...]]
    capabilities: Mapping[str, tuple[str, ...]]
    supports: Mapping[str, Supports]
    models: Mapping[str, type[BaseModel]]
    settings: Mapping[str, Mapping[str, Any]]
    required: tuple[str, ...] = ()

    def at(self, point: str, key: str | None = None) -> tuple[Contribution, ...]:
        """Вклады точки по порядку конфига; key отбирает ключ регистрации (вид транспорта, имя команды)."""
        return tuple(item for item in self.points.get(point, ()) if key is None or item.key == key)

    def named(self, point: str, name: str) -> Contribution | None:
        """Вклад точки с ключом по полному имени `<plugin-id>.<key>` или None."""
        return next((item for item in self.at(point) if item.name == name), None)

    def provider(self, capability: str) -> str | None:
        """Первый по порядку конфига включённый поставщик способности; ключевая удовлетворяет требование без ключа."""
        if capability in KERNEL_CAPABILITIES:
            return KERNEL
        providers = {
            plugin_id
            for name, plugin_ids in self.capabilities.items()
            if _satisfies(name, capability)
            for plugin_id in plugin_ids
        }
        return next((plugin_id for plugin_id in self.plugins if plugin_id in providers), None)

    def record_types(self) -> tuple[RecordType, ...]:
        """Типы записей точки records у включённых плагинов."""
        return tuple(item.value for item in self.at("records"))


@dataclass(frozen=True)
class _Api:
    """PluginApi одного register: копит вклады, хуки и supports."""

    manifest: Manifest
    settings: Mapping[str, Any]
    data_dir: Path
    cache_dir: Path
    contributions: list[Contribution] = field(default_factory=list)
    hooks: list[Contribution] = field(default_factory=list)
    probed: list[Supports] = field(default_factory=list)

    @property
    def plugin_id(self) -> str:
        return self.manifest.id

    def add(self, point: str, contribution: object, key: str = "") -> None:
        if not self._fits(point, contribution, key):
            raise ValueError(message(KERNEL, "plugin.point", plugin=self.plugin_id, point=point))
        if not self._declared(point, contribution, key):
            raise ValueError(message(KERNEL, "query.schema", plugin=self.plugin_id, query=key))
        self.contributions.append(self._made(point, contribution, key))

    def forged(self) -> Contribution | None:
        """Первый вклад или хук в списках api, которого не дали бы add и on."""
        points = (
            item
            for item in self.contributions
            if not self._fits(item.point, item.value, item.key)
            or not self._declared(item.point, item.value, item.key)
            or item != self._made(item.point, item.value, item.key)
        )
        hooks = (
            item
            for item in self.hooks
            if item.point not in HOOKS
            or item != Contribution(self.plugin_id, item.point, "", self.plugin_id, item.value)
        )
        return next(itertools.chain(points, hooks), None)

    def _made(self, point: str, contribution: object, key: str) -> Contribution:
        name = key if point in MODE_KEYED else f"{self.plugin_id}.{key}" if key else self.plugin_id
        return Contribution(self.plugin_id, point, key, name, contribution)

    def _fits(self, point: str, contribution: object, key: str) -> bool:
        spec = POINTS.get(point)
        provided = point not in CAPABILITY_POINTS or not {point, f"{point}:{key}"}.isdisjoint(self.manifest.provides)
        own_kind = isinstance(contribution, RecordType) and contribution.kind.startswith(f"{self.plugin_id}.")
        return spec is not None and spec.keyed == bool(key) and provided and (point != "records" or own_kind)

    def _declared(self, point: str, contribution: object, key: str) -> bool:
        """Запрос из Manifest.queries это Query с той же схемой; Query без записи в манифесте не годится."""
        spec = self.manifest.queries.get(key) if point == "queries" else None
        if not isinstance(contribution, Query):
            return spec is None
        return spec == query_spec(contribution.args, contribution.answer, contribution.version)

    def set_supports(self, supports: Supports) -> None:
        problems = validate_manifest(self.manifest.model_copy(update={"supports": supports}))
        if problems:
            raise ValueError(problems[0])
        self.probed.append(supports)

    def on(self, hook: str, handler: Hook) -> None:
        if hook not in HOOKS:
            raise ValueError(message(KERNEL, "plugin.hook", plugin=self.plugin_id, hook=hook))
        self.hooks.append(Contribution(self.plugin_id, hook, "", self.plugin_id, handler))


class Scope(Protocol):
    """Вид для вклада плагина plugin_id: его настройки в варианте, остальное как у вызова."""

    def __call__(self, plugin_id: str) -> View: ...


def load(plugin_ids: Sequence[str], deployer: Layer | None, data_dir: Path, cache_root: Path) -> Registry:
    """Реестр: discover, validate_manifest, resolve, register, ключи ru и en (kernel.plugin.i18n); не падает."""
    required = deployer.required if deployer else ()
    ids = tuple(dict.fromkeys((*plugin_ids, *required)))
    found = discover(ids)
    manifests = {plugin_id: _manifest(plugin_id, module) for plugin_id, module in found.items()}
    reasons = _nonempty({plugin_id: _static_problems(module, deployer) for plugin_id, module in found.items()})
    reasons |= _disabled(resolve(_kept(manifests, reasons)))
    loaded = {
        plugin_id: register(found[plugin_id], base_settings(item, deployer), data_dir, cache_root / plugin_id)
        for plugin_id, item in manifests.items()
        if plugin_id not in reasons
    }
    reasons |= {plugin_id: (item,) for plugin_id, item in loaded.items() if isinstance(item, Message)}
    reasons |= _record_conflicts({plugin_id: item for plugin_id, item in loaded.items() if isinstance(item, Loaded)})
    final = {status.manifest.id: status for status in resolve(_kept(manifests, reasons))}
    statuses = {
        plugin_id: final.get(plugin_id) or PluginStatus(manifest=item, enabled=False, reasons=reasons[plugin_id])
        for plugin_id, item in manifests.items()
    }
    enabled = {plugin_id: loaded[plugin_id] for plugin_id, status in statuses.items() if status.enabled}
    kernel = copy.deepcopy(deployer.settings.get(KERNEL, {})) if deployer else {}
    return _registry(ids, required, statuses, enabled, kernel)


def deployer_layer(path: Path = DEPLOYER_FILE) -> Layer:
    """Слой deployer из файла развёртывания и поверх него, по ключам, необязательного <имя>.local.json с секретами."""
    local = path.with_suffix(".local.json")
    overlay = json.loads(local.read_text(encoding="utf-8")) if local.exists() else {}
    return Layer(name="deployer", **_overlaid(json.loads(path.read_text(encoding="utf-8")), overlay))


def _overlaid(base: Mapping[str, Any], overlay: Mapping[str, Any]) -> dict[str, Any]:
    """base, где ключи overlay заменяют значения, а словари под одним ключом сливаются по ключам."""
    merged = dict(base)
    for key, value in overlay.items():
        both = isinstance(value, dict) and isinstance(merged.get(key), dict)
        merged[key] = _overlaid(merged[key], value) if both else value
    return merged


def discover(plugin_ids: Sequence[str]) -> Mapping[str, ModuleType | Message]:
    """Модуль `planner.plugins.<pkg>` или entry point `planner.plugins` по id; нет модуля: kernel.plugin.missing."""
    return {plugin_id: _module(plugin_id) for plugin_id in plugin_ids}


def resolve(manifests: Sequence[Manifest]) -> tuple[PluginStatus, ...]:
    """Граф способностей по порядку конфига с KERNEL_CAPABILITIES; kernel.plugin.requires, kernel.field.conflict."""
    reasons = _unmet(manifests, {})
    reasons = _unmet(manifests, {**reasons, **_field_conflicts([item for item in manifests if item.id not in reasons])})
    enabled = [item for item in manifests if item.id not in reasons]
    return tuple(
        PluginStatus(manifest=item, enabled=False, reasons=reasons[item.id])
        if item.id in reasons
        else PluginStatus(manifest=item, enabled=True, providers=_providers(item, enabled))
        for item in manifests
    )


def register(module: ModuleType, settings: Mapping[str, Any], data_dir: Path, cache_dir: Path) -> Loaded | Message:
    """register(api): add без provides или вклад мимо add kernel.plugin.point, on вне HOOKS kernel.plugin.hook."""
    api = _Api(module.MANIFEST, MappingProxyType(copy.deepcopy(dict(settings))), data_dir, cache_dir)
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        module.register(api)
    except Exception as error:
        return _failure(module.MANIFEST.id, error)
    forged = api.forged()
    if forged is not None:
        return message(KERNEL, "plugin.point", plugin=module.MANIFEST.id, point=forged.point)
    return Loaded(
        manifest=module.MANIFEST,
        model=getattr(module, "Settings", None),
        settings=api.settings,
        contributions=tuple(api.contributions),
        hooks=tuple(api.hooks),
        supports=api.probed[-1] if api.probed else module.MANIFEST.supports,
    )


def base_settings(manifest: Manifest, deployer: Layer | None) -> dict[str, Any]:
    """api.settings плагина: schema_defaults его схемы, поверх них слой deployer, с ключами DEPLOYER_ONLY."""
    layered = deployer.settings.get(manifest.id, {}) if deployer else {}
    return copy.deepcopy({**schema_defaults(manifest.settings), **layered})


def check_settings(manifest: Manifest, model: type[BaseModel] | None, values: Mapping[str, Any]) -> tuple[Message, ...]:
    """Значения моделью Settings плагина; нет модели при непустой схеме или отказ: kernel.plugin.settings (plugin)."""
    fits = not values and not manifest.settings.get("properties") if model is None else _validates(model, values)
    return () if fits else (message(KERNEL, "plugin.settings", plugin=manifest.id),)


def check_params(registry: Registry, params: VariantParams) -> tuple[Message, ...]:
    """Параметры варианта: плагины включены, настройки проходят их Settings, пространство kernel KernelSettings."""
    unknown = [plugin_id for plugin_id in params.plugins if plugin_id not in registry.statuses]
    unguarded = [
        plugin_id
        for plugin_id in registry.required
        if plugin_id not in params.plugins or not _enabled(registry, plugin_id)
    ]
    settings = [
        problem
        for plugin_id in params.plugins
        if _enabled(registry, plugin_id)
        for problem in check_settings(
            registry.statuses[plugin_id].manifest,
            registry.models.get(plugin_id),
            plugin_settings(registry, params, plugin_id),
        )
    ]
    kernel = _validates(KernelSettings, _layered(registry, params, KERNEL))
    return (
        *(message(KERNEL, "plugin.missing", plugin=plugin_id) for plugin_id in dict.fromkeys((*unknown, *unguarded))),
        *settings,
        *(() if kernel else (message(KERNEL, "plugin.settings", plugin=KERNEL),)),
    )


def locked_keys(registry: Registry) -> Mapping[str, frozenset[str]]:
    """Ключи деплойера по пространствам (deployer_keys схем и KernelSettings) для merge_layers(locked)."""
    return MappingProxyType({namespace: _locked(registry, namespace) for namespace in (KERNEL, *registry.statuses)})


def plugin_settings(registry: Registry, params: VariantParams, plugin_id: str) -> Mapping[str, Any]:
    """view.settings: настройки плагина в варианте поверх его api.settings, ключи деплойера только из реестра."""
    return MappingProxyType(_layered(registry, params, plugin_id))


def kernel_settings(registry: Registry, params: VariantParams) -> KernelSettings:
    """view.kernel: пространство kernel варианта поверх слоёв default и deployer."""
    return KernelSettings.model_validate(_layered(registry, params, KERNEL))


def first(
    registry: Registry,
    point: str,
    scope: Scope,
    ask: Callable[[Any, View], R | None],
    key: str | None = None,
    excluded: Collection[str] = (),
) -> R | None:
    """Правило first: вклады точки по порядку конфига без excluded, первый ответ не None; ask получает вид плагина."""
    answers = (ask(item.value, scope(item.plugin_id)) for item in _asked(registry, point, key, excluded))
    return next((answer for answer in answers if answer is not None), None)


def collect(
    registry: Registry,
    point: str,
    scope: Scope,
    ask: Callable[[Any, View], R],
    key: str | None = None,
    excluded: Collection[str] = (),
) -> tuple[tuple[str, R], ...]:
    """Правила collect и sum: ответы вкладов точки без excluded по порядку конфига с id плагина; сводит потребитель."""
    return tuple(
        (item.plugin_id, ask(item.value, scope(item.plugin_id))) for item in _asked(registry, point, key, excluded)
    )


def provides(registry: Registry, plugin_id: str, capability: str) -> bool:
    """Даёт ли плагин способность; ключевая способность удовлетворяет требование без ключа."""
    status = registry.statuses.get(plugin_id)
    return status is not None and any(_satisfies(name, capability) for name in status.manifest.provides)


def _asked(registry: Registry, point: str, key: str | None, excluded: Collection[str]) -> tuple[Contribution, ...]:
    return tuple(item for item in registry.at(point, key) if item.plugin_id not in excluded)


def foreign_changes(
    registry: Registry, plugin_id: str, changes: Sequence[Change], records: Records
) -> tuple[Message, ...]:
    """Чужая запись kernel.change.foreign, поле записи базы вне Manifest.fields плагина kernel.change.field."""
    owners = {item.value.cls: item for item in registry.at("records")}
    status = registry.statuses.get(plugin_id)
    declared = status.manifest.fields if status else {}
    return tuple(
        problem
        for change in changes
        for problem in (
            _field_problems(declared, plugin_id, change, records)
            if _kind(change) in RECORD_KINDS.values()
            else _owner_problems(owners, plugin_id, change)
        )
    )


def dictionaries(registry: Registry, lang: str) -> Mapping[str, Mapping[str, str]]:
    """Переводы kernel и включённых плагинов на языке lang: пространство -> ключ -> шаблон ICU MessageFormat."""
    if lang not in LANGS:
        return MappingProxyType({})
    translated = [
        plugin_id for plugin_id, status in registry.statuses.items() if status.enabled and status.manifest.i18n
    ]
    plugins = {
        namespace: _translations(module, lang)
        for namespace, module in discover(translated).items()
        if not isinstance(module, Message)
    }
    kernel = json.loads((KERNEL_I18N / f"{lang}.json").read_text(encoding="utf-8"))
    return MappingProxyType({KERNEL: kernel, **plugins})


def _registry(
    ids: tuple[str, ...],
    required: tuple[str, ...],
    statuses: Mapping[str, PluginStatus],
    enabled: Mapping[str, Loaded],
    kernel: Mapping[str, Any],
) -> Registry:
    return Registry(
        plugins=ids,
        required=required,
        statuses=MappingProxyType(dict(statuses)),
        points=_grouped((item.point, item) for plugin in enabled.values() for item in plugin.contributions),
        hooks=_grouped((item.point, item) for plugin in enabled.values() for item in plugin.hooks),
        capabilities=_grouped(
            (name, plugin_id) for plugin_id, plugin in enabled.items() for name in plugin.manifest.provides
        ),
        supports=MappingProxyType({
            plugin_id: plugin.supports for plugin_id, plugin in enabled.items() if plugin.supports
        }),
        models=MappingProxyType({plugin_id: plugin.model for plugin_id, plugin in enabled.items() if plugin.model}),
        settings=MappingProxyType({
            **{plugin_id: plugin.settings for plugin_id, plugin in enabled.items()},
            KERNEL: kernel,
        }),
    )


def _module(plugin_id: str) -> ModuleType | Message:
    try:
        module = _import(plugin_id) if PLUGIN_ID.fullmatch(plugin_id) else None
    except Exception as error:
        return _failure(plugin_id, error)
    manifest = getattr(module, "MANIFEST", None)
    if isinstance(manifest, Manifest) and manifest.id == plugin_id and callable(getattr(module, "register", None)):
        return module
    return message(KERNEL, "plugin.missing", plugin=plugin_id)


def _import(plugin_id: str) -> ModuleType | None:
    name = f"{PLUGIN_PACKAGE}.{plugin_id.replace('-', '_')}"
    try:
        return importlib.import_module(name)
    except ModuleNotFoundError as error:
        if error.name is None or not name.startswith(error.name):
            raise
    return next((point.load() for point in entry_points(group=ENTRY_POINT_GROUP, name=plugin_id)), None)


def _failure(plugin_id: str, error: Exception) -> Message:
    reason = error.args[0] if error.args else None
    return reason if isinstance(reason, Message) else message(KERNEL, "plugin.failed", plugin=plugin_id)


def _unmet(manifests: Sequence[Manifest], reasons: Mapping[str, tuple[Message, ...]]) -> dict[str, tuple[Message, ...]]:
    enabled = [item for item in manifests if item.id not in reasons]
    found = {
        item.id: tuple(
            message(KERNEL, "plugin.requires", plugin=item.id, capability=name)
            for name in item.requires
            if _provider(name, enabled) is None
        )
        for item in enabled
    }
    unmet = {plugin_id: problems for plugin_id, problems in found.items() if problems}
    return _unmet(manifests, {**reasons, **unmet}) if unmet else dict(reasons)


def _field_conflicts(manifests: Sequence[Manifest]) -> dict[str, tuple[Message, ...]]:
    owners: dict[tuple[str, str], tuple[dict[str, Any], str]] = {}
    reasons = {}
    for item in manifests:
        declared = {(entity, name): schema for entity, fields in item.fields.items() for name, schema in fields.items()}
        clashes = tuple(
            message(KERNEL, "field.conflict", entity=entity, field=name, plugin=owners[entity, name][1])
            for (entity, name), schema in declared.items()
            if owners.get((entity, name), (schema,))[0] != schema
        )
        if clashes:
            reasons[item.id] = clashes
        else:
            owners = {**{place: (schema, item.id) for place, schema in declared.items()}, **owners}
    return reasons


def _providers(manifest: Manifest, enabled: Sequence[Manifest]) -> dict[str, str]:
    found = {name: _provider(name, enabled) for name in (*manifest.requires, *manifest.optional)}
    return {name: plugin_id for name, plugin_id in found.items() if plugin_id is not None}


def _provider(capability: str, enabled: Sequence[Manifest]) -> str | None:
    if capability in KERNEL_CAPABILITIES:
        return KERNEL
    return next((item.id for item in enabled if any(_satisfies(name, capability) for name in item.provides)), None)


def _satisfies(provided: str, required: str) -> bool:
    return provided == required or provided.startswith(f"{required}:")


def _grouped(pairs: Iterable[tuple[str, T]]) -> Mapping[str, tuple[T, ...]]:
    groups: dict[str, tuple[T, ...]] = {}
    for name, item in pairs:
        groups[name] = (*groups.get(name, ()), item)
    return MappingProxyType(groups)


def _record_conflicts(loaded: Mapping[str, Loaded]) -> dict[str, tuple[Message, ...]]:
    taken: set[object] = {*RECORD_KINDS.values(), *RECORD_KINDS}
    reasons = {}
    for plugin_id, plugin in loaded.items():
        held = set(taken)
        clashes: list[Message] = []
        for kind in (item.value for item in plugin.contributions if item.point == "records"):
            if {kind.cls, kind.kind} & held:
                clashes.append(message(KERNEL, "plugin.record", plugin=plugin_id, kind=kind.kind))
            held |= {kind.cls, kind.kind}
        if clashes:
            reasons[plugin_id] = tuple(clashes)
        else:
            taken = held
    return reasons


def _kind(change: Change) -> type:
    return type(change.record) if isinstance(change, Put) else change.kind


def _owner_problems(owners: Mapping[type, Contribution], plugin_id: str, change: Change) -> Iterator[Message]:
    owner = owners.get(_kind(change))
    if owner is None or owner.plugin_id != plugin_id:
        kind = owner.value.kind if owner else _kind(change).__name__
        record_id = change.record.id if isinstance(change, Put) else change.id
        yield message(KERNEL, "change.foreign", plugin=plugin_id, kind=kind, id=record_id)


def _field_problems(
    declared: Mapping[str, Mapping[str, Any]], plugin_id: str, change: Change, records: Records
) -> Iterator[Message]:
    entity = ENTITIES.get(_kind(change)) if isinstance(change, Put) else None
    if entity is None:
        return
    before = records.get(_kind(change), change.record.id)
    old, new = (before.fields if before else {}), change.record.fields
    for name in dict.fromkeys((*old, *new)):
        if name not in declared.get(entity, {}) and old.get(name, ABSENT) != new.get(name, ABSENT):
            yield message(KERNEL, "change.field", plugin=plugin_id, entity=entity, field=name)


def _enabled(registry: Registry, plugin_id: str) -> bool:
    status = registry.statuses.get(plugin_id)
    return status is not None and status.enabled


def _validates(model: type[BaseModel], values: Mapping[str, Any]) -> bool:
    try:
        model.model_validate(values)
    except (ValidationError, AttributeError, TypeError):
        return False
    return True


def _layered(registry: Registry, params: VariantParams, namespace: str) -> dict[str, Any]:
    locked = _locked(registry, namespace)
    chosen = {key: value for key, value in params.settings.get(namespace, {}).items() if key not in locked}
    return copy.deepcopy({**registry.settings.get(namespace, {}), **chosen})


def _locked(registry: Registry, namespace: str) -> frozenset[str]:
    if namespace == KERNEL:
        return _kernel_locked()
    status = registry.statuses.get(namespace)
    return deployer_keys(status.manifest.settings) if status else frozenset()


@cache
def _kernel_locked() -> frozenset[str]:
    return deployer_keys(KernelSettings.model_json_schema())


def _manifest(plugin_id: str, module: ModuleType | Message) -> Manifest:
    if not isinstance(module, Message):
        return module.MANIFEST
    return Manifest(id=plugin_id, version="0.0.0", contract=CONTRACT_VERSION)


def _static_problems(module: ModuleType | Message, deployer: Layer | None) -> tuple[Message, ...]:
    if isinstance(module, Message):
        return (module,)
    manifest = module.MANIFEST
    model = getattr(module, "Settings", None)
    return (
        validate_manifest(manifest)
        or check_settings(manifest, model, base_settings(manifest, deployer))
        or _i18n_problems(module)
    )


def _i18n_problems(module: ModuleType) -> tuple[Message, ...]:
    if not module.MANIFEST.i18n:
        return ()
    try:
        ru, en = _translations(module, "ru"), _translations(module, "en")
    except (OSError, ValueError):
        return (message(KERNEL, "plugin.i18n", plugin=module.MANIFEST.id),)
    same = isinstance(ru, dict) and isinstance(en, dict) and set(ru) == set(en)
    return () if same else (message(KERNEL, "plugin.i18n", plugin=module.MANIFEST.id),)


def _translations(module: ModuleType, lang: str) -> dict[str, str]:
    file = getattr(module, "__file__", None)
    path = Path(file).parent / "i18n" / f"{lang}.json" if file else None
    return json.loads(path.read_text(encoding="utf-8")) if path and path.exists() else {}


def _nonempty(reasons: Mapping[str, tuple[Message, ...]]) -> dict[str, tuple[Message, ...]]:
    return {plugin_id: problems for plugin_id, problems in reasons.items() if problems}


def _disabled(statuses: Iterable[PluginStatus]) -> dict[str, tuple[Message, ...]]:
    return {status.manifest.id: status.reasons for status in statuses if not status.enabled}


def _kept(manifests: Mapping[str, Manifest], reasons: Mapping[str, tuple[Message, ...]]) -> list[Manifest]:
    return [item for plugin_id, item in manifests.items() if plugin_id not in reasons]
