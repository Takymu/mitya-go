import sys
import types
from dataclasses import replace
from functools import cache

import pytest
from pydantic import BaseModel, Field

from planner.kernel import FROZEN
from planner.kernel.changes import Actor
from planner.kernel.manifest import Manifest
from planner.kernel.runtime import loader, read
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime
from planner.kernel.settings import DEPLOYER_ONLY, Layer

CLOCK = "2026-10-19T08:00:00+03:00"
DISPATCHER = Actor(kind="session", id="s1")


class GuardSettings(BaseModel):
    model_config = FROZEN

    strict: bool = True
    secret: str = Field(default="", json_schema_extra=DEPLOYER_ONLY)


def plugin(plugin_id, settings=None):
    module = types.ModuleType(f"planner.plugins.{plugin_id}")
    schema = {"settings": settings.model_json_schema()} if settings else {}
    module.MANIFEST = Manifest(id=plugin_id, version="1.0.0", contract="1.0", **schema)
    module.register = lambda api: None
    if settings:
        module.Settings = settings
    return module


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    for module in (plugin("guard", GuardSettings), plugin("watch")):
        monkeypatch.setitem(sys.modules, module.__name__, module)
    deployer = Layer(
        name="deployer",
        plugins=("guard",),
        required=("watch",),
        settings={"guard": {"secret": "s3", "strict": False}},
    )
    registry = cache(lambda plugins: loader.load(plugins, deployer, tmp_path / "data", tmp_path / "cache"))
    return Runtime(store=open_store(tmp_path / "store", ()), registry=registry, deployer=deployer, clock=lambda: CLOCK)


def test_settings_are_the_defaults_of_a_new_plan_without_deployer_keys(runtime):
    view = read.answer(runtime, DISPATCHER, "kernel.settings", {})

    assert view.params.plugins == ("guard", "watch")
    assert view.params.settings["guard"] == {"strict": False}
    assert view.required == ("watch",)
    assert view.kernel_schema["properties"]["tiers"]["x-layer"] == "deployer"
    assert {"seed", "time_limit_s", "no_improve_s", "from_scratch", "engine"} <= view.kernel_schema["properties"].keys()


def test_settings_carry_no_namespace_outside_the_plugin_set(runtime):
    settings = {**runtime.deployer.settings, "lots": {"path": "/srv/secret.csv"}}
    deployer = runtime.deployer.model_copy(update={"settings": settings})

    view = read.answer(replace(runtime, deployer=deployer), DISPATCHER, "kernel.settings", {})

    assert "lots" not in view.params.settings and view.params.settings["guard"] == {"strict": False}


def test_settings_carry_the_kernel_defaults_without_deployer_keys(runtime):
    view = read.answer(runtime, DISPATCHER, "kernel.settings", {})

    assert view.params.settings["kernel"] == {
        "engine": None,
        "from_scratch": False,
        "time_limit_s": 20,
        "no_improve_s": 6,
        "seed": 42,
    }
