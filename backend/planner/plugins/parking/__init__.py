"""Плагин парковки: минуты поиска места и пешего пути у адреса для машины в плане и в симуляции."""

from __future__ import annotations

from pydantic import BaseModel, Field

from planner.kernel import FROZEN
from planner.kernel.api import PluginApi, Query, query_spec
from planner.kernel.manifest import Manifest
from planner.kernel.settings import DEPLOYER_ONLY
from planner.kernel.views import NoArgs
from planner.plugins.parking.records import load_config, load_parkings
from planner.plugins.parking.systems import CAR, PLUGIN, ParkingModel, ParkingPlan


class Settings(BaseModel):
    """Файл констант и список парковок в папке данных (только деплойер) и разброс занятости между парковками."""

    model_config = FROZEN

    config: str = Field(default="config/parking.yaml", json_schema_extra=DEPLOYER_ONLY)
    parkings: str = Field(default="", json_schema_extra=DEPLOYER_ONLY)
    lot_spread_s: float = Field(default=1.8, ge=0.0, le=5.0)


MANIFEST = Manifest(
    id=PLUGIN,
    version="1.0.0",
    contract="1.1",
    provides=(f"arrival:{CAR}",),
    requires=(f"travel-time:{CAR}",),
    settings=Settings.model_json_schema(),
    fields={"order": {"window_start": {"type": "integer"}, "window_end": {"type": "integer"}}},
    i18n=PLUGIN,
    queries={"plan": query_spec(NoArgs, ParkingPlan)},
)


def register(api: PluginApi) -> None:
    """Загружает константы и парковки из папки данных и регистрирует поставщика arrival:car и объяснения."""
    settings = Settings.model_validate(api.settings)
    parkings = load_parkings(api.data_dir / settings.parkings) if settings.parkings else ()
    model = ParkingModel(load_config(api.data_dir / settings.config), parkings)
    api.add("arrival", model, key=CAR)
    api.add("explanations", model.explain)
    api.add("queries", Query(model.read_plan, NoArgs, ParkingPlan), key="plan")
