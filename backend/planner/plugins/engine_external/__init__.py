"""Внешний движок: решатель подпроцессом или по HTTP, экземпляр словаря и ответ в JSON."""

import shlex
import shutil

from planner.kernel.api import PluginApi
from planner.kernel.manifest import Manifest
from planner.kernel.messages import message
from planner.kernel.vocabulary import Limits, Supports

from .engine import PLUGIN, HttpEngine, ProcessEngine, Settings

FEATURES = frozenset({
    "order-window",
    "route-window",
    "allowed",
    "capacity",
    "drop-price",
    "pair-price",
    "leg-price",
    "distance-price",
    "fixed-price",
    "soft-start-upper",
    "soft-route-end",
    "break",
    "load-spread",
    "zone-return",
    "first-visit",
    "initial-solution",
})

LIMITS = Limits(
    routes=256,
    orders=1000,
    nodes=1000,
    kinds=4,
    zones=64,
    price=10**6,
    prices={"drop-price": 10**12, "pair-price": 2**40, "leg-price": 10**9},
)

MANIFEST = Manifest(
    id=PLUGIN,
    version="1.0.0",
    contract="1.1",
    provides=("engine",),
    requires=("instance",),
    supports=Supports(features=FEATURES, limits=LIMITS),
    settings=Settings.model_json_schema(),
    i18n=PLUGIN,
)


def register(api: PluginApi) -> None:
    """Регистрирует движок по HTTP, если задан адрес, иначе подпроцессом; без команды плагин выключается."""
    settings = Settings.model_validate(api.settings)
    if settings.url:
        api.add("engine", HttpEngine())
        return
    argv = shlex.split(settings.command)
    if not argv or shutil.which(argv[0]) is None:
        raise ValueError(message(PLUGIN, "not-found", command=settings.command))
    api.add("engine", ProcessEngine())
