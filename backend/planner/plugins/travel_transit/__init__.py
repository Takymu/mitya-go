"""Плагин общественного транспорта: время в пути по частотному графу Москвы и форма пути по линиям."""

from __future__ import annotations

from pydantic import BaseModel, Field

from planner.kernel import FROZEN
from planner.kernel.api import PluginApi, Query, query_spec
from planner.kernel.manifest import Manifest
from planner.kernel.settings import DEPLOYER_ONLY
from planner.plugins.travel_transit import network
from planner.plugins.travel_transit.transit import PLUGIN, PUBLIC, Transit, TripAnswer, TripArgs


class Settings(BaseModel):
    """Папка файлов сети metro.json.gz и ground.json.gz в папке данных развёртывания (только деплойер)."""

    model_config = FROZEN

    data: str = Field(default="transit/moscow", json_schema_extra=DEPLOYER_ONLY)
    external_shapes: bool = True
    shape_urls: dict[str, str] = Field(default={}, json_schema_extra=DEPLOYER_ONLY)


MANIFEST = Manifest(
    id=PLUGIN,
    version="1.0.0",
    contract="1.1",
    provides=(f"travel-time:{PUBLIC}",),
    settings=Settings.model_json_schema(),
    i18n=PLUGIN,
    queries={"trip": query_spec(TripArgs, TripAnswer)},
)


def register(api: PluginApi) -> None:
    """Читает сеть из папки данных (без читаемых файлов плагин выключается) и регистрирует travel-time:public и trip."""
    settings = Settings.model_validate(api.settings)
    transit = Transit(api.data_dir / settings.data, api.cache_dir, api.data_dir / "cache" / "shapes", settings.shape_urls)
    network.load(transit.folder)
    api.add("travel-time", transit, key=PUBLIC)
    api.add("queries", Query(transit.trip, TripArgs, TripAnswer), key="trip")
