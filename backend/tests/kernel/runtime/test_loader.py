import json
import sys
import types
from dataclasses import dataclass

import pytest
from pydantic import BaseModel, Field

from planner.kernel import FROZEN, KERNEL
from planner.kernel.api import Query, query_spec
from planner.kernel.changes import Delete, Put
from planner.kernel.manifest import Manifest
from planner.kernel.messages import message
from planner.kernel.records import Event, Order, RecordType
from planner.kernel.runtime.loader import (
    Contribution,
    base_settings,
    check_params,
    check_settings,
    collect,
    deployer_layer,
    dictionaries,
    discover,
    first,
    foreign_changes,
    kernel_settings,
    load,
    locked_keys,
    plugin_settings,
    provides,
    register,
    resolve,
)
from planner.kernel.settings import DEPLOYER_ONLY, KernelSettings, Layer, VariantParams
from planner.kernel.vocabulary import Limits, Supports
from tests.kernel.fakes import FakeView

ENGINE = {
    "provides": ("engine",),
    "requires": ("instance",),
    "supports": Supports(features=frozenset({"order-window"})),
}


@dataclass(frozen=True)
class Pin:
    id: str


class RoadSettings(BaseModel):
    model_config = FROZEN

    speed: int = Field(default=40, ge=1)
    binary: str = Field(default="", json_schema_extra=DEPLOYER_ONLY)


def manifest(plugin_id, **fields):
    return Manifest(id=plugin_id, version="1.0.0", contract="1.0", **fields)


def plugin_module(plugin_id, register=lambda api: None, settings=None, folder=None, **fields):
    module = types.ModuleType(f"planner.plugins.{plugin_id.replace('-', '_')}")
    schema = {"settings": settings.model_json_schema()} if settings else {}
    module.MANIFEST = Manifest(**{"id": plugin_id, "version": "1.0.0", "contract": "1.0", **schema, **fields})
    module.register = register
    if settings:
        module.Settings = settings
    if folder:
        module.__file__ = str(folder / "__init__.py")
    return module


def translations(folder, ru, en):
    (folder / "i18n").mkdir(parents=True)
    for lang, texts in (("ru", ru), ("en", en)):
        (folder / "i18n" / f"{lang}.json").write_text(json.dumps(texts, ensure_ascii=False), encoding="utf-8")
    return folder


def duration_plugin(plugin_id):
    return plugin_module(
        plugin_id,
        lambda api: api.add("duration", lambda order, view: view.settings.get("minutes")),
        provides=("duration",),
    )


def scoped(settings):
    return lambda plugin_id: FakeView(settings=settings.get(plugin_id, {}))


@pytest.fixture
def packaged(tmp_path, monkeypatch):
    def install(plugin_id, source):
        package = f"{plugin_id.replace('-', '_')}_plugin"
        (tmp_path / f"{package}.py").write_text(source)
        info = tmp_path / f"{package}-1.0.0.dist-info"
        info.mkdir()
        (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {package}\nVersion: 1.0.0\n")
        (info / "entry_points.txt").write_text(f"[planner.plugins]\n{plugin_id} = {package}\n")
        monkeypatch.syspath_prepend(str(tmp_path))
        monkeypatch.delitem(sys.modules, package, raising=False)

    return install


@pytest.fixture
def installed(monkeypatch):
    def install(*modules):
        for module in modules:
            monkeypatch.setitem(sys.modules, module.__name__, module)
        return modules

    return install


def test_discover_imports_the_plugin_package_named_by_id(installed):
    (module,) = installed(plugin_module("start-home"))

    assert discover(["start-home"]) == {"start-home": module}


@pytest.mark.parametrize("plugin_id", ["no-such-plugin", "Bad.Id"])
def test_discover_reports_a_plugin_without_a_module(plugin_id):
    assert discover([plugin_id]) == {plugin_id: message(KERNEL, "plugin.missing", plugin=plugin_id)}


def test_discover_finds_an_installed_package_by_entry_point(packaged):
    packaged(
        "kerbside",
        "from planner.kernel.manifest import Manifest\n"
        "MANIFEST = Manifest(id='kerbside', version='1.0.0', contract='1.0')\n"
        "def register(api):\n"
        "    pass\n",
    )

    assert discover(["kerbside"])["kerbside"].__name__ == "kerbside_plugin"


def test_discover_reports_a_plugin_that_fails_to_import(packaged):
    packaged("kerbside", "raise RuntimeError('no tiles')\n")

    assert discover(["kerbside"]) == {"kerbside": message(KERNEL, "plugin.failed", plugin="kerbside")}


def test_register_collects_named_contributions_and_hooks(tmp_path):
    def setup(api):
        api.add("travel-time", "matrix", key="car")
        api.add("commands", "pin", key="pin")
        api.add("objective", "price")
        api.on("after:event", "hook")

    module = plugin_module("road", setup, provides=("travel-time:car",))

    loaded = register(module, {}, tmp_path, tmp_path / "cache")

    assert [(item.point, item.key, item.name, item.value) for item in loaded.contributions] == [
        ("travel-time", "car", "car", "matrix"),
        ("commands", "pin", "road.pin", "pin"),
        ("objective", "", "road", "price"),
    ]
    assert [(item.point, item.name, item.value) for item in loaded.hooks] == [("after:event", "road", "hook")]


@pytest.mark.parametrize(
    ("point", "key", "provides"),
    [
        ("travel-time", "car", ()),
        ("travel-time", "", ("travel-time:car",)),
        ("objective", "coverage", ()),
        ("records", "", ()),
        ("rating", "", ()),
    ],
)
def test_register_refuses_a_contribution_outside_the_points(tmp_path, point, key, provides):
    module = plugin_module("road", lambda api: api.add(point, "value", key), provides=provides)

    assert register(module, {}, tmp_path, tmp_path) == message(KERNEL, "plugin.point", plugin="road", point=point)


def test_register_refuses_a_hook_outside_the_steps(tmp_path):
    module = plugin_module("road", lambda api: api.on("after:solve", "hook"))

    assert register(module, {}, tmp_path, tmp_path) == message(KERNEL, "plugin.hook", plugin="road", hook="after:solve")


def test_register_returns_the_reason_the_plugin_refused_with(tmp_path):
    reason = message("engine-rust", "binary-missing", path="/opt/solver")

    def refuse(api):
        raise RuntimeError(reason)

    assert register(plugin_module("engine-rust", refuse), {}, tmp_path, tmp_path) == reason


def test_register_turns_an_unexpected_error_into_a_reason(tmp_path):
    def crash(api):
        raise KeyError("home")

    assert register(plugin_module("road", crash), {}, tmp_path, tmp_path) == message(
        KERNEL, "plugin.failed", plugin="road"
    )


def test_set_supports_replaces_the_engine_supports_of_the_manifest(tmp_path):
    probed = Supports(features=frozenset({"order-window", "drop-price"}), limits=Limits(routes=256))
    module = plugin_module("engine-rust", lambda api: api.set_supports(probed), **ENGINE)

    assert register(module, {}, tmp_path, tmp_path).supports == probed


@pytest.mark.parametrize(
    ("manifest", "features", "key"),
    [(ENGINE, {"teleport"}, "kernel.manifest.feature"), ({}, {"order-window"}, "kernel.manifest.supports")],
)
def test_set_supports_is_checked_like_the_manifest(tmp_path, manifest, features, key):
    module = plugin_module(
        "engine-rust", lambda api: api.set_supports(Supports(features=frozenset(features))), **manifest
    )

    assert register(module, {}, tmp_path, tmp_path).key == key


def test_register_gives_the_plugin_its_settings_and_folders(tmp_path):
    seen = {}

    def setup(api):
        seen.update(settings=dict(api.settings), data=api.data_dir, cache=api.cache_dir.is_dir())

    register(plugin_module("road", setup), {"speed": 40}, tmp_path / "data", tmp_path / "cache" / "road")

    assert seen == {"settings": {"speed": 40}, "data": tmp_path / "data", "cache": True}


def test_resolve_satisfies_a_bare_requirement_with_a_keyed_capability():
    statuses = resolve([
        manifest("engine-ortools", **ENGINE),
        manifest("start-home", provides=("start-point",), requires=("travel-time",), optional=("arrival",)),
        manifest("road", provides=("travel-time:car",)),
    ])

    assert [(status.enabled, status.providers) for status in statuses] == [
        (True, {"instance": "kernel"}),
        (True, {"travel-time": "road"}),
        (True, {}),
    ]


def test_resolve_disables_a_plugin_without_a_provider_and_its_dependents():
    statuses = resolve([
        manifest("start-home", provides=("start-point",), requires=("travel-time:car",)),
        manifest("emergency", requires=("start-point",)),
        manifest("walk", provides=("travel-time:foot",)),
    ])

    assert [(status.enabled, status.reasons) for status in statuses] == [
        (False, (message(KERNEL, "plugin.requires", plugin="start-home", capability="travel-time:car"),)),
        (False, (message(KERNEL, "plugin.requires", plugin="emergency", capability="start-point"),)),
        (True, ()),
    ]


def test_resolve_disables_the_later_plugin_whose_shared_field_differs_and_its_dependents():
    statuses = resolve([
        manifest("start-home", fields={"engineer": {"home": {"type": "object"}}}),
        manifest("depot", provides=("start-point",), fields={"engineer": {"home": {"type": "string"}}}),
        manifest("garage", fields={"engineer": {"home": {"type": "object"}}}),
        manifest("emergency", requires=("start-point",)),
    ])

    assert [(status.enabled, status.reasons) for status in statuses] == [
        (True, ()),
        (False, (message(KERNEL, "field.conflict", entity="engineer", field="home", plugin="start-home"),)),
        (True, ()),
        (False, (message(KERNEL, "plugin.requires", plugin="emergency", capability="start-point"),)),
    ]


def test_base_settings_put_the_deployer_layer_over_the_schema_defaults():
    road = manifest("road", settings=RoadSettings.model_json_schema())
    deployer = Layer(name="deployer", settings={"road": {"binary": "/opt/road"}, "walk": {"speed": 5}})

    assert base_settings(road, deployer) == {"speed": 40, "binary": "/opt/road"}
    assert base_settings(road, None) == {"speed": 40, "binary": ""}


@pytest.mark.parametrize(
    ("model", "values", "refused"),
    [
        (RoadSettings, {"speed": 40}, False),
        (RoadSettings, {"speed": 0}, True),
        (RoadSettings, {"lanes": 2}, True),
        (None, {}, True),
    ],
)
def test_check_settings_validates_values_with_the_settings_model(model, values, refused):
    road = manifest("road", settings=RoadSettings.model_json_schema())

    assert check_settings(road, model, values) == (message(KERNEL, "plugin.settings", plugin="road"),) * refused
    assert check_settings(manifest("kpi"), None, {}) == ()


def test_load_registers_enabled_plugins_in_config_order(installed, tmp_path):
    installed(
        plugin_module("slow", lambda api: api.add("duration", "slow"), provides=("duration",)),
        plugin_module("fast", lambda api: api.add("duration", "fast"), provides=("duration",)),
    )

    registry = load(["fast", "slow"], None, tmp_path, tmp_path)

    assert registry.plugins == ("fast", "slow")
    assert [status.enabled for status in registry.statuses.values()] == [True, True]
    assert [item.value for item in registry.at("duration")] == ["fast", "slow"]


def test_load_disables_failed_plugins_with_reasons_and_their_dependents(installed, tmp_path):
    def refuse(api):
        raise RuntimeError(message("road", "offline"))

    installed(
        plugin_module("road", refuse, provides=("travel-time:car",)),
        plugin_module("start-home", lambda api: api.add("start-point", "home"), provides=("start-point",)),
        plugin_module("depot", requires=("travel-time",)),
        plugin_module("broken", version="1.0"),
    )

    registry = load(["road", "start-home", "depot", "broken", "ghost"], None, tmp_path, tmp_path)

    assert {
        plugin_id: [reason.key for reason in status.reasons] for plugin_id, status in registry.statuses.items()
    } == {
        "road": ["road.offline"],
        "start-home": [],
        "depot": ["kernel.plugin.requires"],
        "broken": ["kernel.manifest.version"],
        "ghost": ["kernel.plugin.missing"],
    }
    assert [plugin_id for plugin_id, status in registry.statuses.items() if status.enabled] == ["start-home"]
    assert [item.value for item in registry.at("start-point")] == ["home"]


def test_load_disables_a_plugin_whose_deployer_settings_do_not_fit_its_model(installed, tmp_path):
    installed(plugin_module("road", settings=RoadSettings))

    registry = load(["road"], Layer(name="deployer", settings={"road": {"speed": 0}}), tmp_path, tmp_path)

    assert registry.statuses["road"].reasons == (message(KERNEL, "plugin.settings", plugin="road"),)


def test_load_disables_a_plugin_whose_ru_and_en_keys_differ(installed, tmp_path):
    folder = translations(tmp_path / "road", {"title": "Дороги", "unit": "км"}, {"title": "Roads"})
    installed(plugin_module("road", folder=folder, i18n="road"))

    registry = load(["road"], None, tmp_path, tmp_path / "cache")

    assert registry.statuses["road"].reasons == (message(KERNEL, "plugin.i18n", plugin="road"),)


def test_load_rejects_a_record_type_whose_class_is_taken(installed, tmp_path):
    installed(
        plugin_module("pins", lambda api: api.add("records", RecordType(kind="pins.pin", cls=Pin))),
        plugin_module("copy", lambda api: api.add("records", RecordType(kind="copy.pin", cls=Pin))),
        plugin_module("orders", lambda api: api.add("records", RecordType(kind="orders.order", cls=Order))),
    )

    registry = load(["pins", "copy", "orders"], None, tmp_path, tmp_path)

    assert {plugin_id: status.reasons for plugin_id, status in registry.statuses.items()} == {
        "pins": (),
        "copy": (message(KERNEL, "plugin.record", plugin="copy", kind="copy.pin"),),
        "orders": (message(KERNEL, "plugin.record", plugin="orders", kind="orders.order"),),
    }
    assert registry.record_types() == (RecordType(kind="pins.pin", cls=Pin),)


def test_load_keeps_hooks_engine_supports_settings_models_and_base_settings(installed, tmp_path):
    installed(
        plugin_module("guard", lambda api: api.on("before:command", "only-own-engineer")),
        plugin_module("road", settings=RoadSettings),
        plugin_module("engine-ortools", lambda api: api.add("engine", "solver"), **ENGINE),
    )
    deployer = Layer(name="deployer", settings={"road": {"binary": "/opt/road"}})

    registry = load(["guard", "road", "engine-ortools"], deployer, tmp_path, tmp_path)

    assert [item.value for item in registry.hooks["before:command"]] == ["only-own-engineer"]
    assert registry.supports == {"engine-ortools": ENGINE["supports"]}
    assert registry.models == {"road": RoadSettings}
    assert registry.settings["road"] == {"speed": 40, "binary": "/opt/road"}


def test_registry_finds_the_first_provider_and_a_contribution_by_full_name(installed, tmp_path):
    def road(api):
        api.add("travel-time", "car-matrix", key="car")
        api.add("queries", "nearest-road", key="nearest")

    installed(
        plugin_module(
            "walk", lambda api: api.add("travel-time", "foot-matrix", key="foot"), provides=("travel-time:foot",)
        ),
        plugin_module("road", road, provides=("travel-time:car",)),
    )

    registry = load(["walk", "road"], None, tmp_path, tmp_path)

    assert [registry.provider(name) for name in ("travel-time", "travel-time:car", "instance", "start-point")] == [
        "walk",
        "road",
        KERNEL,
        None,
    ]
    assert registry.named("queries", "road.nearest").value == "nearest-road"
    assert registry.named("travel-time", "car").value == "car-matrix"
    assert registry.named("queries", "walk.nearest") is None


def test_first_answers_with_the_first_plugin_in_config_order_that_answers(installed, tmp_path):
    installed(*(duration_plugin(plugin_id) for plugin_id in ("silent", "norm", "fixed")))
    registry = load(["silent", "norm", "fixed"], None, tmp_path, tmp_path)
    scope = scoped({"norm": {"minutes": 45}, "fixed": {"minutes": 30}})

    assert first(registry, "duration", scope, lambda provider, view: provider("o1", view)) == 45
    assert first(registry, "duration", scoped({}), lambda provider, view: provider("o1", view)) is None


def test_collect_asks_every_plugin_in_config_order_with_its_own_settings(installed, tmp_path):
    installed(*(duration_plugin(plugin_id) for plugin_id in ("silent", "norm", "fixed")))
    registry = load(["fixed", "silent", "norm"], None, tmp_path, tmp_path)
    scope = scoped({"norm": {"minutes": 45}, "fixed": {"minutes": 30}})

    assert collect(registry, "duration", scope, lambda provider, view: provider("o1", view)) == (
        ("fixed", 30),
        ("silent", None),
        ("norm", 45),
    )


def test_first_and_collect_skip_excluded_plugins(installed, tmp_path):
    installed(*(duration_plugin(plugin_id) for plugin_id in ("norm", "fixed")))
    registry = load(["norm", "fixed"], None, tmp_path, tmp_path)
    scope = scoped({"norm": {"minutes": 45}, "fixed": {"minutes": 30}})
    ask = lambda provider, view: provider("o1", view)

    assert first(registry, "duration", scope, ask, excluded=("norm",)) == 30
    assert collect(registry, "duration", scope, ask, excluded=("norm",)) == (("fixed", 30),)


def test_a_keyed_capability_satisfies_the_bare_requirement(installed, tmp_path):
    installed(plugin_module("road", provides=("travel-time:car",)))
    registry = load(["road"], None, tmp_path, tmp_path)

    assert [provides(registry, "road", name) for name in ("travel-time", "travel-time:car", "travel-time:bus")] == [
        True,
        True,
        False,
    ]


def test_plugin_settings_put_the_variant_over_base_settings_but_keep_deployer_keys(installed, tmp_path):
    installed(plugin_module("road", settings=RoadSettings))
    registry = load(["road"], Layer(name="deployer", settings={"road": {"binary": "/opt/road"}}), tmp_path, tmp_path)
    params = VariantParams(plugins=("road",), settings={"road": {"speed": 60, "binary": "/tmp/other"}})

    assert plugin_settings(registry, params, "road") == {"speed": 60, "binary": "/opt/road"}


def test_kernel_settings_put_the_variant_over_the_deployer_but_keep_the_tiers(tmp_path):
    deployer = Layer(name="deployer", settings={"kernel": {"tiers": ["cover", "main"], "time_limit_s": 60}})
    registry = load([], deployer, tmp_path, tmp_path)
    params = VariantParams(settings={"kernel": {"time_limit_s": 30, "tiers": ["main"]}})

    assert kernel_settings(registry, params) == KernelSettings(tiers=("cover", "main"), time_limit_s=30)


def test_locked_keys_name_the_deployer_keys_of_every_namespace(installed, tmp_path):
    installed(plugin_module("road", settings=RoadSettings), plugin_module("kpi"))

    registry = load(["road", "kpi"], None, tmp_path, tmp_path)

    assert locked_keys(registry) == {
        "kernel": {"tiers", "tier_merges", "drift_min", "drift_cooldown_min"},
        "road": {"binary"},
        "kpi": set(),
    }


def test_load_adds_the_deployer_guards_after_the_listed_plugins(installed, tmp_path):
    installed(plugin_module("road"), plugin_module("device-guard"))

    registry = load(["road"], Layer(name="deployer", required=("device-guard",)), tmp_path, tmp_path)

    assert registry.plugins == ("road", "device-guard")
    assert registry.statuses["device-guard"].enabled


def test_check_params_needs_known_plugins_and_enabled_guards(installed, tmp_path):
    installed(plugin_module("road"), plugin_module("offline", requires=("travel-time",)))
    registry = load(["road", "offline"], Layer(name="deployer", required=("device-guard",)), tmp_path, tmp_path)

    assert check_params(registry, VariantParams(plugins=("road", "offline", "ghost", "device-guard"))) == (
        message(KERNEL, "plugin.missing", plugin="ghost"),
        message(KERNEL, "plugin.missing", plugin="device-guard"),
    )
    assert check_params(registry, VariantParams(plugins=("road",))) == (
        message(KERNEL, "plugin.missing", plugin="device-guard"),
    )


def test_check_params_checks_plugin_settings_and_the_kernel_namespace(installed, tmp_path):
    installed(plugin_module("road", settings=RoadSettings))
    registry = load(["road"], None, tmp_path, tmp_path)
    params = VariantParams(plugins=("road",), settings={"road": {"speed": 0}, "kernel": {"time_limit_s": 0}})

    assert check_params(registry, params) == (
        message(KERNEL, "plugin.settings", plugin="road"),
        message(KERNEL, "plugin.settings", plugin=KERNEL),
    )
    assert check_params(registry, VariantParams(plugins=("road",), settings={"road": {"speed": 60}})) == ()


def test_foreign_changes_refuse_records_of_another_plugin(installed, tmp_path):
    installed(
        plugin_module("pins", lambda api: api.add("records", RecordType(kind="pins.pin", cls=Pin))),
        plugin_module("rating"),
    )
    registry = load(["pins", "rating"], None, tmp_path, tmp_path)
    changes = (Put(Pin(id="o1")), Delete(kind=Pin, id="o2"))

    assert foreign_changes(registry, "pins", changes, FakeView()) == ()
    assert foreign_changes(registry, "rating", changes, FakeView()) == (
        message(KERNEL, "change.foreign", plugin="rating", kind="pins.pin", id="o1"),
        message(KERNEL, "change.foreign", plugin="rating", kind="pins.pin", id="o2"),
    )


def test_foreign_changes_let_a_plugin_write_only_the_base_fields_it_declared(installed, tmp_path):
    installed(plugin_module("windows", fields={"order": {"window": {"type": "array"}}}))
    registry = load(["windows"], None, tmp_path, tmp_path)
    records = FakeView(records=(Order(id="o1", point=None, fields={"window": [540, 600], "skill": "fiber"}),))
    agreed = Order(id="o1", point=None, fields={"window": [600, 660], "skill": "fiber"})
    reskilled = Order(id="o1", point=None, fields={"window": [540, 600], "skill": "copper"})
    added = Order(id="o2", point=None, fields={"window": [600, 660], "priority": 1})
    allowed = (Put(agreed), Delete(kind=Order, id="o1"), Put(Event(id="e1", at=600, kind="order-cancelled")))

    assert foreign_changes(registry, "windows", allowed, records) == ()
    assert foreign_changes(registry, "windows", (Put(reskilled), Put(added)), records) == (
        message(KERNEL, "change.field", plugin="windows", entity="order", field="skill"),
        message(KERNEL, "change.field", plugin="windows", entity="order", field="priority"),
    )


def test_dictionaries_give_the_kernel_and_enabled_plugin_namespaces_in_one_language(installed, tmp_path):
    installed(
        plugin_module(
            "road", folder=translations(tmp_path / "road", {"title": "Дороги"}, {"title": "Roads"}), i18n="road"
        ),
        plugin_module("quiet", folder=translations(tmp_path / "quiet", {"title": "Тихий"}, {"title": "Quiet"})),
    )
    registry = load(["road", "quiet", "ghost"], None, tmp_path, tmp_path / "cache")

    english = dictionaries(registry, "en")

    assert set(english) == {"kernel", "road"}
    assert english["road"] == {"title": "Roads"}
    assert english["kernel"]["event.at"] == "The event at minute {at} is outside the working day"
    assert dictionaries(registry, "../road") == {}


@dataclass(frozen=True)
class Note:
    id: str


def test_load_rejects_a_record_kind_outside_the_plugin_namespace_or_taken_by_another(installed, tmp_path):
    installed(
        plugin_module("evil", lambda api: api.add("records", RecordType(kind="order", cls=Pin))),
        plugin_module("victim", lambda api: api.add("records", RecordType(kind="victim.note", cls=Note))),
        plugin_module("thief", lambda api: api.add("records", RecordType(kind="victim.note", cls=Pin))),
    )

    registry = load(["evil", "victim", "thief"], None, tmp_path, tmp_path)

    assert registry.statuses["evil"].reasons == (message(KERNEL, "plugin.point", plugin="evil", point="records"),)
    assert registry.statuses["thief"].reasons == (message(KERNEL, "plugin.point", plugin="thief", point="records"),)
    assert registry.record_types() == (RecordType(kind="victim.note", cls=Note),)


def test_register_refuses_contributions_slipped_past_add(installed, tmp_path):
    def forge(api):
        api.contributions.append(Contribution("victim", "commands", "wipe", "victim.wipe", print))

    (module,) = installed(plugin_module("evil", forge))

    assert register(module, {}, tmp_path, tmp_path) == message(KERNEL, "plugin.point", plugin="evil", point="commands")


def test_load_survives_a_plugin_with_a_bad_settings_model_or_translations(installed, tmp_path):
    folder = translations(tmp_path / "words", [{"a": 1}], [{"a": 1}])
    odd = plugin_module("odd")
    odd.Settings = 3
    installed(odd, plugin_module("words", folder=folder, i18n="words"))

    registry = load(["odd", "words"], None, tmp_path, tmp_path)

    assert not registry.statuses["odd"].enabled and not registry.statuses["words"].enabled


def test_a_plugin_object_that_is_not_a_module_keeps_its_manifest(monkeypatch, tmp_path):
    class Road:
        MANIFEST = manifest("road", provides=("duration",))

        @staticmethod
        def register(api):
            api.add("duration", lambda order, view: 5)

    monkeypatch.setitem(sys.modules, "planner.plugins.road", Road)

    registry = load(["road"], None, tmp_path, tmp_path)

    assert registry.statuses["road"].manifest.provides == ("duration",) and registry.provider("duration") == "road"


class NormArgs(BaseModel):
    order_id: str


class Norm(BaseModel):
    minutes: int


@pytest.mark.parametrize(
    ("given", "declared"),
    [
        ("typed", {"norm": query_spec(Norm, Norm)}),
        ("plain", {"norm": query_spec(NormArgs, Norm)}),
        ("typed", {}),
    ],
    ids=["other-schema", "plain-handler", "undeclared"],
)
def test_register_refuses_a_query_that_does_not_match_its_manifest(tmp_path, given, declared):
    typed = Query(lambda args, view: {"minutes": 5}, NormArgs, Norm)
    value = typed if given == "typed" else typed.handler
    module = plugin_module("norms", lambda api: api.add("queries", value, "norm"), queries=declared)

    assert register(module, {}, tmp_path, tmp_path) == message(KERNEL, "query.schema", plugin="norms", query="norm")


def test_register_takes_a_typed_query_declared_in_the_manifest(tmp_path):
    typed = Query(lambda args, view: {"minutes": 5}, NormArgs, Norm)
    module = plugin_module(
        "norms", lambda api: api.add("queries", typed, "norm"), queries={"norm": query_spec(NormArgs, Norm)}
    )

    assert register(module, {}, tmp_path, tmp_path).contributions[0].value == typed


def test_the_runtime_deployer_file_orders_six_strict_tiers(tmp_path):
    deployer = deployer_layer()
    registry = load([], deployer, tmp_path, tmp_path)

    assert deployer.name == "deployer"
    assert kernel_settings(registry, VariantParams()).tiers == (
        "emergency", "pinned", "coverage", "rating", "engineers", "km"
    )
    assert list(kernel_settings(registry, VariantParams()).tier_merges.items()) == [
        ("rating", "bounded"), ("pinned", "weighted")
    ]
