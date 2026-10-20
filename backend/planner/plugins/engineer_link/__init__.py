"""Плагин engineer-link: привязка инженера к устройству ссылкой или QR с токеном устройства и статус на связи."""

from __future__ import annotations

from functools import partial

from planner.kernel.api import PluginApi, Query, query_spec
from planner.kernel.manifest import Manifest
from planner.kernel.records import RecordType
from planner.kernel.views import NoArgs
from planner.plugins.engineer_link.systems import (
    PLUGIN,
    DeviceLink,
    Me,
    Presence,
    Settings,
    issue,
    me,
    own_engineer_only,
    presence,
    resolve_device,
    revoke,
)

MANIFEST = Manifest(
    id=PLUGIN,
    version="1.0.0",
    contract="1.1",
    provides=(PLUGIN,),
    requires=("field-http",),
    settings=Settings.model_json_schema(),
    i18n=PLUGIN,
    frontend=True,
    queries={
        "me": query_spec(NoArgs, Me),
        "presence": query_spec(NoArgs, list[Presence]),
    },
    irreversible=("issue", "revoke"),
)


def register(api: PluginApi) -> None:
    """Запись привязки, лицо по токену, команды выдачи и снятия, запросы и хуки своего инженера у команд и импорта."""
    api.add("records", RecordType(f"{PLUGIN}.device", DeviceLink, scope="global"))
    api.add("actor", partial(resolve_device, api.cache_dir))
    api.add("commands", partial(issue, api.cache_dir), key="issue")
    api.add("commands", revoke, key="revoke")
    api.add("queries", Query(me, NoArgs, Me), key="me")
    api.add("queries", Query(presence, NoArgs, list[Presence]), key="presence")
    api.on("before:command", own_engineer_only)
    api.on("before:import", own_engineer_only)
