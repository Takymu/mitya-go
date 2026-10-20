"""Плагин reachability: куда инженер успеет доехать в момент T и кому можно отдать заявку."""

from __future__ import annotations

from planner.kernel.api import PluginApi, Query, query_spec
from planner.kernel.manifest import Manifest
from planner.plugins.reachability.candidates import Candidate, CandidatesArgs, candidates
from planner.plugins.reachability.reach import PLUGIN, Reach, ReachArgs, Settings, reach

ANSWERS = {"reach": (reach, ReachArgs, Reach), "candidates": (candidates, CandidatesArgs, tuple[Candidate, ...])}

MANIFEST = Manifest(
    id=PLUGIN,
    version="1.0.0",
    contract="1.1",
    provides=(PLUGIN,),
    requires=("travel-time", "start-point"),
    optional=("rating",),
    settings=Settings.model_json_schema(),
    i18n=PLUGIN,
    frontend=True,
    queries={key: query_spec(args, answer) for key, (_, args, answer) in ANSWERS.items()},
)


def register(api: PluginApi) -> None:
    """Запросы зоны и кандидатов со схемами из манифеста."""
    for key, (handler, args, answer) in ANSWERS.items():
        api.add("queries", Query(handler, args, answer), key=key)
