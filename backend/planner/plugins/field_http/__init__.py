"""Плагин field-http: приём фактов с поля от внешних производителей по HTTP, телефона инженера и трекеров."""

from __future__ import annotations

from planner.kernel.api import PluginApi
from planner.kernel.manifest import Manifest
from planner.plugins.field_http.intake import PLUGIN, Settings, push, tracker

MANIFEST = Manifest(
    id=PLUGIN,
    version="1.0.0",
    contract="1.0",
    provides=(PLUGIN, "field-events"),
    settings=Settings.model_json_schema(),
    fields={"day": {"timezone": {"type": "string"}}},
    i18n=PLUGIN,
)


def register(api: PluginApi) -> None:
    """Команда push для пакета телефона и точка intake tracker для тела трекера."""
    api.add("commands", push, key="push")
    api.add("intake", tracker, key="tracker")
