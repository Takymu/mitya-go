"""Плагин start-home: выбранные инженеры выезжают из дома."""

from __future__ import annotations

import zlib
from collections.abc import Iterator, Sequence
from dataclasses import asdict, replace

from pydantic import BaseModel, Field

from planner.kernel import FROZEN
from planner.kernel.api import Moment, PluginApi, StartPoint, View
from planner.kernel.changes import Change, Put
from planner.kernel.evaluation import Evaluation, Explanation
from planner.kernel.manifest import Manifest
from planner.kernel.messages import message
from planner.kernel.records import Day, Engineer, Order, RecordType
from planner.kernel.vocabulary import Minute
from planner.plugins.start_home.home import Home, home_of, point_of

PLACE = {"type": "object"}


class Settings(BaseModel):
    """Кто выезжает из дома: все, список инженеров или доля share по устойчивому хешу id; ready_at это минута готовности."""

    model_config = FROZEN

    everyone: bool = False
    engineers: tuple[str, ...] = ()
    share: float = Field(0.0, ge=0, le=1)
    ready_at: Minute | None = None


MANIFEST = Manifest(
    id="start-home",
    version="1.0.0",
    contract="1.0",
    provides=("start-point",),
    settings=Settings.model_json_schema(),
    fields={
        "engineer": {
            "home": PLACE,
            "start": PLACE,
            "workforce_id": {"type": "string"},
            "start_modes": {"type": "array", "items": {"type": "string"}},
        },
        "day": {"office": PLACE},
    },
    i18n="start-home",
    frontend=True,
)


def register(api: PluginApi) -> None:
    """Вклады плагина."""
    api.add("records", RecordType("start-home.home", Home))
    api.add("start-point", start_point)
    api.add("explanations", explain)
    api.on("after:import", remember_homes)


def start_point(engineer: Engineer, view: View) -> StartPoint | None:
    """Дом выбранного инженера; не выбран или дома нет: None."""
    settings = Settings.model_validate(view.settings)
    if not (chosen(engineer, settings) and allowed(engineer)):
        return None
    home = home_in(engineer, view)
    return StartPoint(home.point, settings.ready_at) if home else None


def explain(evaluation: Evaluation, view: View) -> Iterator[Explanation]:
    """Строка о старте невыехавших выбранных инженеров: дом не разрешён, выезд из дома от этого плагина или дома нет."""
    settings = Settings.model_validate(view.settings)
    for engineer in view.all(Engineer):
        state = view.day.engineers.get(engineer.id)
        if chosen(engineer, settings) and not (state and state.position):
            home, start = home_in(engineer, view), view.start_point(engineer)
            if not allowed(engineer) and start is not None:
                yield Explanation(message("start-home", "not-allowed"), engineer_id=engineer.id, topic="start")
            elif home is None and start is not None:
                yield Explanation(message("start-home", "no-home"), engineer_id=engineer.id, topic="start")
            elif home is not None and start == StartPoint(home.point, settings.ready_at):
                path = "from-home-synthetic" if home.synthetic else "from-home"
                yield Explanation(message("start-home", path), engineer_id=engineer.id, topic="start")


def remember_homes(moment: Moment, view: View) -> Sequence[Change]:
    """Записи домов после импорта, чтобы дом не сдвигался, когда событие добавит заявку."""
    missing = (engineer for engineer in view.all(Engineer) if view.get(Home, engineer.id) is None)
    changes = []
    for engineer in missing:
        home = home_in(engineer, view)
        if home is None:
            continue
        fields = {**engineer.fields, "home": asdict(home.point)}
        changes.extend((Put(replace(engineer, fields=fields)), Put(home)))
    return changes


def chosen(engineer: Engineer, settings: Settings) -> bool:
    """Выезжает ли инженер из дома по настройкам."""
    return settings.everyone or engineer.id in settings.engineers or fraction(engineer.id) < settings.share


def fraction(engineer_id: str) -> float:
    """Устойчивая доля инженера в [0, 1) по CRC32 его id."""
    return zlib.crc32(engineer_id.encode()) / 2**32


def allowed(engineer: Engineer) -> bool:
    """Разрешён ли инженеру выезд из дома: без поля start_modes разрешены все режимы."""
    modes = engineer.fields.get("start_modes")
    return modes is None or "home" in modes


def home_in(engineer: Engineer, view: View) -> Home | None:
    """Запомненный дом инженера, иначе дом по записям дня вида: офис дня и точки всех заявок."""
    remembered = view.get(Home, engineer.id)
    if remembered:
        return remembered
    today = view.get(Day, view.day.day_id)
    office = point_of(today.fields.get("office")) if today else None
    return home_of(engineer, office, (order.point for order in view.all(Order) if order.point))
