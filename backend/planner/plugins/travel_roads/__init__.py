"""Плагин travel-roads: время и расстояние на машине по дорогам OSRM, без него по прямой; линии отрезков для карты."""

from __future__ import annotations

from pydantic import BaseModel, Field

from planner.kernel import FROZEN
from planner.kernel.api import PluginApi
from planner.kernel.manifest import Manifest
from planner.kernel.settings import DEPLOYER_ONLY
from planner.plugins.travel_roads.roads import CAR, PLUGIN, Roads, describe


class Settings(BaseModel):
    """Адрес OSRM (только деплойер); пусто: матрица по прямой с поправкой; shape_url: сервер только для линий карты, пусто: публичный OSRM."""

    model_config = FROZEN

    osrm_url: str = Field(default="", json_schema_extra=DEPLOYER_ONLY)
    shape_url: str = Field(default="", json_schema_extra=DEPLOYER_ONLY)


MANIFEST = Manifest(
    id=PLUGIN,
    version="1.0.0",
    contract="1.1",
    provides=(f"travel-time:{CAR}",),
    optional=(f"arrival:{CAR}",),
    settings=Settings.model_json_schema(),
    i18n=PLUGIN,
)


def register(api: PluginApi) -> None:
    """Поставщик travel-time:car с адресом OSRM из настроек и кэшем ответов в папке плагина, запрос справки describe."""
    settings = Settings.model_validate(api.settings)
    api.add("travel-time", Roads(settings.osrm_url, api.cache_dir, api.data_dir / "cache" / "shapes", settings.shape_url), key=CAR)
    api.add("queries", describe, key="describe")
