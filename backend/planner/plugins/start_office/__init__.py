"""Плагин start-office: инженер выезжает со своей выездной базы или из офиса участка."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Any, Literal

from pydantic import BaseModel

from planner.kernel import FROZEN
from planner.kernel.api import PluginApi, StartPoint, View
from planner.kernel.evaluation import Evaluation, Explanation
from planner.kernel.manifest import Manifest
from planner.kernel.messages import message
from planner.kernel.records import Day, Engineer, Point

PLACE = {"type": "object"}


class Settings(BaseModel):
    """mode office отправляет всех в офис; office_engineers отправляет в офис только этих инженеров."""

    model_config = FROZEN

    mode: Literal["base", "office"] = "base"
    office_engineers: tuple[str, ...] = ()


MANIFEST = Manifest(
    id="start-office",
    version="1.0.0",
    contract="1.0",
    provides=("start-point",),
    settings=Settings.model_json_schema(),
    fields={"engineer": {"start": PLACE}, "day": {"office": PLACE}},
    i18n="start-office",
)


def register(api: PluginApi) -> None:
    """Вклады плагина."""
    api.add("start-point", start_point)
    api.add("explanations", explain)


def start_point(engineer: Engineer, view: View) -> StartPoint | None:
    """База инженера, без неё или по настройке офис дня; нет ни того, ни другого: None."""
    place = chosen(engineer, view)
    return StartPoint(place) if place else None


def explain(evaluation: Evaluation, view: View) -> Iterator[Explanation]:
    """Строка о старте с базы или из офиса для невыехавших инженеров, чей старт дал этот плагин."""
    office = office_of(view)
    for engineer in view.all(Engineer):
        state = view.day.engineers.get(engineer.id)
        place = chosen(engineer, view)
        if place and not (state and state.position) and view.start_point(engineer) == StartPoint(place):
            path = "from-office" if place == office else "from-base"
            yield Explanation(
                message("start-office", path, address=place.address), engineer_id=engineer.id, topic="start"
            )


def chosen(engineer: Engineer, view: View) -> Point | None:
    """Точка выезда по настройкам."""
    settings = Settings.model_validate(view.settings)
    office = office_of(view)
    if settings.mode == "office" or engineer.id in settings.office_engineers:
        return office
    return point_of(engineer.fields.get("start")) or office


def office_of(view: View) -> Point | None:
    """Офис участка из полей дня."""
    today = view.get(Day, view.day.day_id)
    return point_of(today.fields.get("office")) if today else None


def point_of(raw: Any) -> Point | None:
    """Точка из поля {address, lat, lon}; без числовых координат в пределах Земли None."""
    if not isinstance(raw, Mapping):
        return None
    try:
        lat, lon = float(raw["lat"]), float(raw["lon"])
    except (KeyError, TypeError, ValueError):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return Point(lat, lon, str(raw.get("address") or ""))
