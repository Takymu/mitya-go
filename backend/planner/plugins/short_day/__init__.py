"""Плагин short-day: цена позднего окончания маршрута в ярусе км."""

from collections.abc import Iterator

from pydantic import BaseModel, Field

from planner.kernel import FROZEN
from planner.kernel.api import Nodes, PluginApi, View
from planner.kernel.evaluation import Evaluation, Explanation
from planner.kernel.manifest import Manifest
from planner.kernel.messages import message
from planner.kernel.terms import SoftEnd

PLUGIN = "short-day"


class Settings(BaseModel):
    """Желаемое время конца дня и цена минуты после него для выбранных инженеров."""

    model_config = FROZEN

    enabled: bool = False
    after_min: int = Field(default=17 * 60, ge=0, le=24 * 60)
    per_min: int = Field(default=1000, ge=0)
    engineers: tuple[str, ...] = ()


MANIFEST = Manifest(
    id=PLUGIN,
    version="1.0.0",
    contract="1.0",
    settings=Settings.model_json_schema(),
    i18n=PLUGIN,
)


def register(api: PluginApi) -> None:
    """Цена конца маршрута и объяснения диспетчеру."""
    api.add("objective", objective)
    api.add("explanations", explanations)


def objective(view: View, nodes: Nodes) -> Iterator[SoftEnd]:
    """Короткий день влияет только на ярус км, сохраняя все старшие приоритеты."""
    settings = Settings.model_validate(view.settings)
    if not settings.enabled:
        return
    for engineer_id in nodes.start_node:
        if not settings.engineers or engineer_id in settings.engineers:
            yield SoftEnd(engineer_id, settings.after_min, "km", settings.per_min)


def explanations(evaluation: Evaluation, view: View) -> Iterator[Explanation]:
    """Поздний конец выбранного маршрута по расписанию валидатора."""
    settings = Settings.model_validate(view.settings)
    if not settings.enabled:
        return
    for engineer_id, route in evaluation.routes.items():
        if settings.engineers and engineer_id not in settings.engineers:
            continue
        if route.visits and route.end > settings.after_min:
            text = message(
                PLUGIN,
                "explain.late-end",
                end=f"{route.end // 60:02d}:{route.end % 60:02d}",
                limit=f"{settings.after_min // 60:02d}:{settings.after_min % 60:02d}",
                minutes=route.end - settings.after_min,
            )
            yield Explanation(text, engineer_id=engineer_id, topic=PLUGIN)
