"""Плагин emergency-stress: слабые места готового плана по авариям в разных точках и минутах дня."""

from __future__ import annotations

from planner.kernel.api import PluginApi, Query, query_spec
from planner.kernel.manifest import Manifest
from planner.kernel.records import RecordType
from planner.kernel.views import NoArgs
from planner.plugins.emergency_stress.report import Report, ReportView, read_report
from planner.plugins.emergency_stress.stress import ID, Settings, stress

TEXT = {"type": "string"}
WHOLE = {"type": "integer"}

MANIFEST = Manifest(
    id=ID,
    version="1.0.0",
    contract="1.1",
    requires=("engine", "emergency-dispatch"),
    settings=Settings.model_json_schema(),
    fields={"order": {"priority": TEXT, "priority_tier": WHOLE, "skill": TEXT, "duration_min": WHOLE}},
    i18n=ID,
    frontend=True,
    queries={"report": query_spec(NoArgs, ReportView)},
)


def register(api: PluginApi) -> None:
    """Запись отчёта, операция проверки и запрос отчёта."""
    api.add("records", RecordType(f"{ID}.report", Report))
    api.add("operations", stress, key="run")
    api.add("queries", Query(read_report, NoArgs, ReportView), key="report")
