"""Плагин lunch-break: обед инженера в дневном окне или в середине длинной смены."""

from __future__ import annotations

from collections.abc import Iterator

from pydantic import BaseModel, Field, model_validator

from planner.kernel import FROZEN, KERNEL
from planner.kernel.api import Nodes, PluginApi, View
from planner.kernel.evaluation import Evaluation, Explanation
from planner.kernel.manifest import Manifest
from planner.kernel.messages import message
from planner.kernel.records import Engineer
from planner.kernel.terms import Break, Constraint

PLUGIN = "lunch-break"
MINUTE = {"type": "integer"}


class Settings(BaseModel):
    """Длительность обеда, его окно, самая короткая смена с обедом и половина окна в середине смены."""

    model_config = FROZEN

    minutes: int = Field(default=45, ge=1, le=240)
    window_from: int = Field(default=13 * 60, ge=0, le=1440)
    window_until: int = Field(default=15 * 60, ge=0, le=1440)
    min_shift: int = Field(default=6 * 60, ge=0, le=1440)
    half_window: int = Field(default=60, ge=0, le=720)

    @model_validator(mode="after")
    def holds_the_lunch(self) -> Settings:
        """Основное и запасное окна вмещают сам обед."""
        if self.window_until - self.window_from < self.minutes or 2 * self.half_window < self.minutes:
            raise ValueError("lunch window shorter than lunch")
        return self


MANIFEST = Manifest(
    id=PLUGIN,
    version="1.0.0",
    contract="1.0",
    provides=("break",),
    uses=("break",),
    settings=Settings.model_json_schema(),
    fields={"engineer": {"shift_start": MINUTE, "shift_end": MINUTE}},
    i18n=PLUGIN,
)


def register(api: PluginApi) -> None:
    """Вклады плагина."""
    api.add("constraints", constraints)
    api.add("explanations", explain)


def constraints(view: View, nodes: Nodes) -> Iterator[Constraint]:
    """Break каждому инженеру, чьё окно обеда ещё не прошло к минуте, когда он свободен."""
    settings = Settings.model_validate(view.settings)
    for engineer_id in nodes.start_node:
        engineer = view.get(Engineer, engineer_id)
        window = lunch_window(engineer, settings)
        if window is None:
            continue
        earliest = max(window[0], ready(view, engineer))
        latest = window[1] - settings.minutes
        if earliest <= latest:
            yield Break(engineer_id, earliest, latest, settings.minutes)


def explain(evaluation: Evaluation, view: View) -> Iterator[Explanation]:
    """Обед в карточке маршрута и строка о маршруте, где обеду не нашлось места."""
    settings = Settings.model_validate(view.settings)
    for engineer_id, route in evaluation.routes.items():
        if route.break_span is not None:
            start, end = route.break_span
            yield Explanation(message(PLUGIN, "planned", start=start, end=end), engineer_id=engineer_id, topic="break")
    for violation in evaluation.violations:
        if violation.message.key != f"{KERNEL}.violation.break":
            continue
        engineer = view.get(Engineer, violation.engineer_id or "")
        window = lunch_window(engineer, settings) if engineer else None
        if window is not None:
            found = message(PLUGIN, "no-room", start=window[0], end=window[1])
            yield Explanation(found, engineer_id=violation.engineer_id, topic="break")


def lunch_window(engineer: Engineer, settings: Settings) -> tuple[int, int] | None:
    """Окно обеда: обычное, если смена его накрывает, иначе середина смены не короче min_shift."""
    start, end = engineer.fields.get("shift_start"), engineer.fields.get("shift_end")
    if start is None or end is None:
        return None
    if start <= settings.window_from and end >= settings.window_until:
        return settings.window_from, settings.window_until
    if end - start < settings.min_shift:
        return None
    middle = (start + end) // 2
    return middle - settings.half_window, middle + settings.half_window


def ready(view: View, engineer: Engineer) -> int:
    """Минута, с которой инженер свободен: начало смены или конец замороженной работы."""
    state = view.day.engineers.get(engineer.id)
    return max(engineer.fields["shift_start"], state.free_at if state else view.day.at)
