"""Движок OR-Tools: экземпляр словаря в модель маршрутизации и поиск с ходом и отменой."""

from planner.kernel.api import PluginApi
from planner.kernel.manifest import Manifest
from planner.kernel.vocabulary import Limits, Supports

from .engine import OrToolsEngine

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
    "first-visit",
    "initial-solution",
})

MANIFEST = Manifest(
    id="engine-ortools",
    version="1.0.0",
    contract="1.0",
    provides=("engine",),
    requires=("instance",),
    supports=Supports(features=FEATURES, limits=Limits(total=2**62)),
    i18n="engine-ortools",
)


def register(api: PluginApi) -> None:
    """Регистрирует движок."""
    api.add("engine", OrToolsEngine())
