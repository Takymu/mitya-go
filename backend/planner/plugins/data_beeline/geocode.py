"""Координаты адресов: кэш, геокодеры по сети из настроек деплойера, центроиды районов; перенос ingest/geocode.py."""

from __future__ import annotations

import csv
import hashlib
import json
import logging
import math
import os
import threading
import time
from collections.abc import Callable, Collection, Mapping
from dataclasses import asdict, dataclass
from functools import cache
from pathlib import Path
from typing import Any

import httpx

from planner.plugins.data_beeline.address import NormalizedAddress, normalize

USER_AGENT = "lct2026-task3-routing/0.1 (hackathon prototype)"
DADATA_URL = "https://suggestions.dadata.ru/suggestions/api/4_1/rs/suggest/address"
YANDEX_URL = "https://geocode-maps.yandex.ru/1.x/"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
PHOTON_URL = "https://photon.komoot.io/api/"
DADATA_QUALITY = {"0": "exact", "1": "exact", "2": "street"}
YANDEX_QUALITY = {"exact": "exact", "number": "exact", "near": "exact", "street": "street"}
MAX_KM_FROM_OFFICE_MOSCOW = 25.0
MAX_KM_FROM_OFFICE_REGION = 120.0
MAX_KM_FROM_DISTRICT_MOSCOW = 5.0
MAX_KM_FROM_DISTRICT_REGION = 25.0
MOSCOW_BBOX = (54.2, 35.1, 56.95, 40.3)
NOMINATIM_DELAY_S = 1.05
DISTRICT_JITTER_M = 300.0
EARTH_RADIUS_KM = 6371.0088
MAX_LOOKUPS = 500
CACHE_LOCK = threading.Lock()
LOOKUP_LOCK = threading.Lock()

Coords = tuple[float, float]


@dataclass(frozen=True)
class Located:
    """Координаты адреса, качество привязки (exact, street, district, manual) и кто их нашёл."""

    lat: float
    lon: float
    quality: str
    provider: str = ""


def load_cache(path: Path) -> dict[str, Located]:
    """Найденные раньше адреса по исходной строке адреса; нет файла или он испорчен: пусто."""
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return {}
    return {
        address: Located(item["lat"], item["lon"], item["quality"], item.get("provider", ""))
        for address, item in raw.items()
    }


def save_cache(path: Path, found: Mapping[str, Located]) -> None:
    """Дописывает найденные адреса в кэш плагина по одному импорту за раз; файл заменяется целиком из черновика."""
    with CACHE_LOCK:
        merged = {address: asdict(item) for address, item in {**load_cache(path), **found}.items()}
        path.parent.mkdir(parents=True, exist_ok=True)
        draft = path.with_suffix(f".{os.getpid()}.tmp")
        draft.write_text(json.dumps(merged, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(draft, path)


@cache
def load_districts(path: Path) -> Mapping[str, Coords]:
    """Центроиды районов из config/districts.csv по названию в нижнем регистре."""
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle, delimiter=";"))
    return {
        row["district"].strip().casefold(): (float(row["lat"]), float(row["lon"]))
        for row in rows
        if row.get("lat") and row.get("lon")
    }


def http_client() -> httpx.Client:
    """Клиент HTTP для геокодеров."""
    return httpx.Client(timeout=20.0, headers={"User-Agent": USER_AGENT}, follow_redirects=True)


class Online:
    """Геокодеры по сети по лестнице ingest/geocode.py; ключ только в запросе провайдеру, httpx не пишет URL в лог."""

    last_nominatim = 0.0

    def __init__(self, client: httpx.Client, names: Collection[str], dadata_key: str, yandex_key: str) -> None:
        logging.getLogger("httpx").setLevel(logging.WARNING)
        self.client = client
        self.dadata_key = dadata_key
        self.yandex_key = yandex_key
        self.lookups_left = MAX_LOOKUPS
        ladder: tuple[tuple[str, Callable[[NormalizedAddress], Located | None]], ...] = (
            ("dadata", self.dadata),
            ("yandex", self.yandex),
            ("nominatim", self.nominatim_structured),
            ("nominatim", self.nominatim_no_korpus),
            ("photon", self.photon),
            ("nominatim", self.nominatim_street_only),
        )
        self.steps = tuple(step for name, step in ladder if name in names)

    def find(self, address: str, office: Coords | None, centre: Coords | None) -> Located | None:
        """Первый правдоподобный ответ по лестнице, один поиск в процессе за раз и не больше MAX_LOOKUPS за импорт."""
        if self.lookups_left <= 0:
            return None
        self.lookups_left -= 1
        parts = normalize(address)
        with LOOKUP_LOCK:
            for step in self.steps:
                try:
                    found = step(parts)
                except Exception:
                    found = None
                if found and plausible(found, parts, office, centre):
                    return found
        return None

    def dadata(self, parts: NormalizedAddress) -> Located | None:
        """Подсказка DaData по исходной строке адреса; точность qc_geo 0-2."""
        headers = {"Authorization": f"Token {self.dadata_key}", "Accept": "application/json"}
        body = self.answer("POST", DADATA_URL, json={"query": parts.raw, "count": 1}, headers=headers)
        data = (body.get("suggestions") or [{}])[0].get("data") or {}
        quality = DADATA_QUALITY.get(str(data.get("qc_geo", "5")))
        if quality is None or data.get("geo_lat") is None or data.get("geo_lon") is None:
            return None
        return Located(float(data["geo_lat"]), float(data["geo_lon"]), quality, "dadata")

    def yandex(self, parts: NormalizedAddress) -> Located | None:
        """Геокодер Яндекса по нормализованному адресу; точность дом или улица."""
        params = {"apikey": self.yandex_key, "geocode": parts.query, "format": "json", "results": 1}
        members = self.answer("GET", YANDEX_URL, params=params)["response"]["GeoObjectCollection"]["featureMember"]
        if not members:
            return None
        found = members[0]["GeoObject"]
        quality = YANDEX_QUALITY.get(found["metaDataProperty"]["GeocoderMetaData"].get("precision", ""))
        if quality is None:
            return None
        lon, lat = found["Point"]["pos"].split()
        return Located(float(lat), float(lon), quality, "yandex")

    def nominatim_structured(self, parts: NormalizedAddress) -> Located | None:
        """Nominatim по улице и дому."""
        if not parts.street or not parts.house:
            return None
        return self.nominatim(street_query(parts, f"{parts.house} {parts.street}"), "exact")

    def nominatim_no_korpus(self, parts: NormalizedAddress) -> Located | None:
        """Nominatim по улице и дому без корпуса и строения."""
        base = parts.house.split("к")[0].split("с")[0]
        if not parts.street or not parts.house or base == parts.house or not base:
            return None
        return self.nominatim(street_query(parts, f"{base} {parts.street}"), "exact")

    def photon(self, parts: NormalizedAddress) -> Located | None:
        """Photon по нормализованному адресу; с номером дома точно, иначе по улице."""
        params = {"q": parts.query, "lang": "ru", "limit": 1}
        features = self.answer("GET", PHOTON_URL, params=params).get("features") or []
        if not features:
            return None
        lon, lat = features[0]["geometry"]["coordinates"]
        quality = "exact" if features[0].get("properties", {}).get("housenumber") else "street"
        return Located(float(lat), float(lon), quality, "photon")

    def nominatim_street_only(self, parts: NormalizedAddress) -> Located | None:
        """Nominatim только по улице."""
        if not parts.street:
            return None
        return self.nominatim(street_query(parts, parts.street), "street")

    def nominatim(self, params: Mapping[str, str], quality: str) -> Located | None:
        """Запрос к Nominatim от всего процесса не чаще раза в NOMINATIM_DELAY_S секунд, как требуют его правила."""
        wait = NOMINATIM_DELAY_S - (time.monotonic() - Online.last_nominatim)
        if wait > 0:
            time.sleep(wait)
        try:
            query = {"format": "jsonv2", "limit": 1, "accept-language": "ru", **params}
            found = self.answer("GET", NOMINATIM_URL, params=query)
        finally:
            Online.last_nominatim = time.monotonic()
        if not found:
            return None
        return Located(float(found[0]["lat"]), float(found[0]["lon"]), quality, "nominatim")

    def answer(self, method: str, url: str, **request: Any) -> Any:
        """Ответ JSON провайдера; код ошибки HTTP это исключение."""
        response = self.client.request(method, url, **request)
        response.raise_for_status()
        return response.json()


def street_query(parts: NormalizedAddress, street: str) -> dict[str, str]:
    """Структурный запрос Nominatim: улица с домом, город или посёлок, страна."""
    return {"street": street, "city": parts.settlement or parts.city, "country": "Россия"}


def plausible(found: Located, parts: NormalizedAddress, office: Coords | None, centre: Coords | None) -> bool:
    """Ответ в Московском регионе и не дальше предела от офиса и от центра района."""
    lat_min, lon_min, lat_max, lon_max = MOSCOW_BBOX
    moscow = parts.city == "Москва"
    office_limit = MAX_KM_FROM_OFFICE_MOSCOW if moscow else MAX_KM_FROM_OFFICE_REGION
    district_limit = MAX_KM_FROM_DISTRICT_MOSCOW if moscow else MAX_KM_FROM_DISTRICT_REGION
    return (
        lat_min <= found.lat <= lat_max
        and lon_min <= found.lon <= lon_max
        and (office is None or haversine_km(found.lat, found.lon, *office) <= office_limit)
        and (centre is None or haversine_km(found.lat, found.lon, *centre) <= district_limit)
    )


def locate(
    address: str,
    district: str,
    known: Mapping[str, Located],
    districts: Mapping[str, Coords],
    online: Online | None = None,
    office: Coords | None = None,
) -> Located | None:
    """Кэш, если он правдоподобен для офиса и района, затем геокодеры по сети, затем центр района; иначе None."""
    key = address.strip()
    centre = districts.get((district or "").strip().casefold())
    cached = known.get(key)
    if cached and (cached.quality == "manual" or plausible(cached, normalize(address), office, centre)):
        return cached
    found = online.find(address, office, centre) if online else None
    if found:
        return found
    return Located(*jitter(*centre, key), "district", "district") if centre else None


def jitter(lat: float, lon: float, key: str) -> Coords:
    """Детерминированный сдвиг до 300 м, чтобы заявки одного района не совпадали точь-в-точь."""
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    angle = (digest[0] / 255.0) * 2 * math.pi
    radius = (digest[1] / 255.0) * DISTRICT_JITTER_M
    north = radius * math.cos(angle) / 111_320.0
    east = radius * math.sin(angle) / (111_320.0 * math.cos(math.radians(lat)))
    return lat + north, lon + east


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Расстояние по большому кругу в км."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi, dlambda = phi2 - phi1, math.radians(lon2 - lon1)
    h = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(h))
