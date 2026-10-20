"""Плагин field-sim: события с поля от симулятора GPS и статусов, повтор и запись дня."""

from __future__ import annotations

from planner.kernel.api import PluginApi, Query, query_spec
from planner.kernel.manifest import Manifest
from planner.kernel.records import RecordType
from planner.kernel.views import NoArgs
from planner.plugins.field_sim.jsonl import record, replay
from planner.plugins.field_sim.simulator import PLUGIN, Settings
from planner.plugins.field_sim.systems import FieldSim, NotHome, Switch, connect, disconnect, driven, enabled, not_home

MANIFEST = Manifest(
    id=PLUGIN,
    version="1.0.0",
    contract="1.0",
    provides=(PLUGIN, "field-events"),
    optional=("arrival:car",),
    settings=Settings.model_json_schema(),
    i18n=PLUGIN,
    queries={"driven": query_spec(NoArgs, list[str]), "enabled": query_spec(NoArgs, bool)},
)


def register(api: PluginApi) -> None:
    """Источник simulator, переключатель дня, объяснения ответа клиента, повтор и запись дня в JSONL."""
    simulator = FieldSim()
    api.add("records", RecordType(f"{PLUGIN}.switch", Switch))
    api.add("records", RecordType(f"{PLUGIN}.not-home", NotHome))
    api.add("commands", connect, key="connect")
    api.add("commands", disconnect, key="disconnect")
    api.add("commands", not_home, key="not-home")
    api.add("queries", Query(driven, NoArgs, list[str]), key="driven")
    api.add("queries", Query(enabled, NoArgs, bool), key="enabled")
    api.add("field-sources", simulator.facts, key="simulator")
    api.add("explanations", simulator.explain)
    api.add("importers", replay, key="jsonl")
    api.add("exporters", record, key="jsonl")
