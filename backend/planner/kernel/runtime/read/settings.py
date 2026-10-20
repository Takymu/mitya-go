"""kernel.settings: умолчания нового плана для "+ план" и окна "Настроить"."""

from __future__ import annotations

from planner.kernel.changes import Actor, Block
from planner.kernel.runtime.commands import Rejected, in_set
from planner.kernel.runtime.day import params_for
from planner.kernel.runtime.view import Runtime
from planner.kernel.settings import KernelSettings
from planner.kernel.views import NoArgs, SettingsView


def read(runtime: Runtime, actor: Actor, args: NoArgs) -> SettingsView | Rejected:
    """params_for слоёв default и deployer без ключей деплойера и чужих пространств, Layer.required, KernelSettings."""
    params = params_for(runtime, ())
    if isinstance(params, Block):
        return Rejected(reasons=(params.reason,))
    schema = KernelSettings.model_json_schema()
    return SettingsView(params=in_set(params), required=runtime.deployer.required, kernel_schema=schema)
