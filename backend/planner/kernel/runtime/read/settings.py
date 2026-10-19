"""kernel.settings: умолчания нового плана для "+ план" и окна "Настроить"."""

from __future__ import annotations

from planner.kernel.changes import Actor
from planner.kernel.runtime.commands import Rejected
from planner.kernel.runtime.view import Runtime
from planner.kernel.views import NoArgs, SettingsView


def read(runtime: Runtime, actor: Actor, args: NoArgs) -> SettingsView | Rejected:
    """merge_layers слоёв default и deployer с locked_keys, Layer.required, KernelSettings.model_json_schema()."""
    raise NotImplementedError
