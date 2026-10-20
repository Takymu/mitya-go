"""Внешний движок: решатель подпроцессом или по HTTP, экземпляр словаря и ответ в JSON."""

import logging
import shlex
import threading
from pathlib import Path
from tempfile import TemporaryDirectory

from planner.kernel import KERNEL, vocabulary
from planner.kernel.api import PluginApi
from planner.kernel.manifest import Manifest
from planner.kernel.messages import message
from planner.kernel.vocabulary import Limits, Supports

from .engine import PLUGIN, HttpEngine, ProcessEngine, Settings, found, run, solver_command

SUPPORTS_TIMEOUT_S = 10
SUPPORTS_BYTES = 1 << 16

log = logging.getLogger(__name__)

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
    """Движок по HTTP по адресу, иначе подпроцессом с возможностями из `<команда> supports`; нет решателя: отказ."""
    settings = Settings.model_validate(api.settings)
    if settings.url:
        api.add("engine", HttpEngine())
        return
    command = solver_command(settings.command)
    if not found(command):
        log.warning("внешний движок: команда %s не найдена", command)
        raise ValueError(message(KERNEL, "plugin.missing", plugin=PLUGIN))
    api.add("engine", ProcessEngine())
    reported = reported_supports(command)
    if reported is not None:
        api.set_supports(reported)


def reported_supports(command: str) -> Supports | None:
    """Supports решателя без пунктов, которых не знает ядро; нет ответа: None, остаются возможности манифеста."""
    answer = bytearray()

    def read(raw: bytes) -> None:
        answer.extend(raw)
        if len(answer) > SUPPORTS_BYTES:
            raise ValueError(f"ответ длиннее {SUPPORTS_BYTES} байт")

    try:
        with TemporaryDirectory(prefix="planner-vrp-") as folder:
            run([*shlex.split(command), "supports"], Path(folder), SUPPORTS_TIMEOUT_S, 0, threading.Event(), read)
        reported = Supports.model_validate_json(answer)
        return reported.model_copy(update={"features": reported.features & vocabulary.FEATURES})
    except (OSError, ValueError) as error:
        log.warning("внешний движок: %s supports не ответил: %s", command, error)
        return None
