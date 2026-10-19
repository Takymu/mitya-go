"""Плагин field-sim: события с поля от симулятора GPS и статусов, повтор и запись дня."""

from __future__ import annotations

from planner.kernel.api import PluginApi
from planner.kernel.manifest import Manifest
from planner.plugins.field_sim.jsonl import record, replay
from planner.plugins.field_sim.simulator import PLUGIN, Settings
from planner.plugins.field_sim.systems import FieldSim

MANIFEST = Manifest(
    id=PLUGIN,
    version="1.0.0",
    contract="1.0",
    provides=(PLUGIN, "field-events"),
    optional=("arrival:car",),
    settings=Settings.model_json_schema(),
    i18n=PLUGIN,
)


def register(api: PluginApi) -> None:
    """Источник simulator, объяснения ответа клиента, повтор и запись дня в JSONL."""
    simulator = FieldSim()
    api.add("field-sources", simulator.facts, key="simulator")
    api.add("explanations", simulator.explain)
    api.add("importers", replay, key="jsonl")
    api.add("exporters", record, key="jsonl")
