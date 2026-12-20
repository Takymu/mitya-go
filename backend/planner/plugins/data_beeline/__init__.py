"""Плагин data-beeline: выгрузка Билайна и встроенные сценарии в день базы, состав бригад и заготовки событий демо."""

from __future__ import annotations

from functools import partial

from planner.kernel.api import PluginApi
from planner.kernel.manifest import Manifest
from planner.kernel.records import RecordType
from planner.plugins.data_beeline.records import DayPresets, DaySource
from planner.plugins.data_beeline.systems import (
    CLOCK_FIELD,
    PLUGIN,
    Settings,
    add_order,
    builtin_days,
    explain_geocode,
    fire_preset,
    import_beeline_csv,
    import_scenario_json,
    resize_crew,
    update_day,
)

TEXT = {"type": "string"}
WHOLE = {"type": "integer"}
PLACE = {"type": "object"}

FIELDS = {
    "order": {
        **{
            name: TEXT
            for name in (
                "external_id",
                "address",
                "address_normalized",
                "district",
                "work_type",
                "hd_type",
                "skill",
                "priority",
                "normative",
                "required_mode",
                "geocode_quality",
                "connection",
                "control_status",
                "control_engineer",
                "wiring",
            )
        },
        **{name: WHOLE for name in ("window_start", "window_end", "priority_tier", "duration_min", "reported_at")},
        **{name: WHOLE for name in ("floor", "entrances", "apartments")},
        "gigabit": {"type": "boolean"},
        "elevator": {"type": "boolean"},
        "reported_live": {"type": "boolean"},
    },
    "engineer": {
        "skills": {"type": "array", "items": TEXT},
        "shift_start": WHOLE,
        "shift_end": WHOLE,
        "start": PLACE,
        "home": PLACE,
        "workforce_id": TEXT,
        "start_modes": {"type": "array", "items": TEXT},
    },
    "day": {"office": PLACE, "timezone": TEXT, CLOCK_FIELD: WHOLE},
}

MANIFEST = Manifest(
    id=PLUGIN,
    version="1.0.0",
    contract="1.0",
    settings=Settings.model_json_schema(),
    fields=FIELDS,
    i18n=PLUGIN,
)


def register(api: PluginApi) -> None:
    """Импорт, список встроенных дней, команды состава и заготовок, объяснения адреса и записи при дне."""
    api.add("importers", partial(import_beeline_csv, api.data_dir, api.cache_dir), key="beeline-csv")
    api.add("importers", partial(import_scenario_json, api.data_dir), key="scenario-json")
    api.add("queries", partial(builtin_days, api.data_dir), key="builtin")
    api.add("commands", partial(resize_crew, api.data_dir), key="resize-crew")
    api.add("commands", fire_preset, key="fire-preset")
    api.add("commands", add_order, key="add-order")
    api.add("commands", update_day, key="update-day")
    api.add("explanations", explain_geocode)
    api.add("records", RecordType(f"{PLUGIN}.source", DaySource))
    api.add("records", RecordType(f"{PLUGIN}.presets", DayPresets))
