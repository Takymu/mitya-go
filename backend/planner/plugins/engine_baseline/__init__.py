"""Базовый движок этапа 1: заявки по очереди первому инженеру, который может взять заявку в конец маршрута."""

from collections.abc import Iterator

from planner.kernel.api import PluginApi, View
from planner.kernel.evaluation import Evaluation, Explanation
from planner.kernel.manifest import Manifest
from planner.kernel.messages import message
from planner.kernel.vocabulary import Supports

from .engine import BaselineEngine

FEATURES = frozenset({
    "order-window",
    "route-window",
    "allowed",
    "extra-service",
    "forbidden-pairs",
    "capacity",
    "range",
    "break",
})

MANIFEST = Manifest(
    id="engine-baseline",
    version="1.0.0",
    contract="1.1",
    provides=("engine",),
    requires=("instance",),
    supports=Supports(features=FEATURES),
    i18n="engine-baseline",
)


def register(api: PluginApi) -> None:
    """Регистрирует движок и строку объяснения плана."""
    api.add("engine", BaselineEngine())
    api.add("explanations", explain)


def explain(evaluation: Evaluation, view: View) -> Iterator[Explanation]:
    """Строка плана о том, как строится базовый вариант, если план посчитал этот движок."""
    if view.plan and view.plan.engine.startswith(f"{MANIFEST.id}@"):
        yield Explanation(message(MANIFEST.id, "plan"))
