"""Маленькая сеть транспорта с ручным расчётом: две линии метро, один автобус и точки вокруг них."""

import gzip
import json
import math

from planner.plugins.travel_transit.network import EARTH_RADIUS_KM

LAT, LON = 55.7, 37.7


def at(east_km, north_km=0.0):
    """Точка в east_km км к востоку по параллели и north_km км к северу от начала."""
    lat = LAT + math.degrees(north_km / EARTH_RADIUS_KM)
    chord = math.sin(east_km / (2 * EARTH_RADIUS_KM)) / math.cos(math.radians(lat))
    return lat, LON + math.degrees(2 * math.asin(chord))


A, B, C = at(0), at(4.5), at(9)
B2, E = at(4.5, -0.1), at(4.5, -6.1)
M, D = at(4.5, 3), at(4.5, 6)
FAR = at(40)

METRO = {
    "lines": {"1": ["Первая", "#ff0000"], "2": ["Вторая", "#00ff00"]},
    "stations": [
        ["a", "Альфа", *A],
        ["b", "Бета", *B],
        ["c", "Гамма", *C],
        ["b2", "Бета-2", *B2],
        ["e", "Эпсилон", *E],
    ],
    "patterns": [
        {
            "line": "1",
            "speed_kmh": 36.0,
            "stations": [0, 1, 2],
            "dist_m": [0, 4500, 9000],
            "shape": [list(A), list(at(2)), list(B), list(C)],
        },
        {"line": "2", "speed_kmh": 36.0, "stations": [3, 4], "dist_m": [0, 6000], "shape": [list(B2), list(E)]},
    ],
    "transfers": [[1, 3, 120], [3, 1, 120]],
}
GROUND = {
    "stops": [["1", "Бета", *B], ["2", "Середина", *M], ["3", "Дельта", *D]],
    "patterns": [{"line": "100", "mode": "bus", "headway_min": 30.0, "stops": [0, 1, 2], "run_min": [3.0, 3.0]}],
}
POINTS = [A, B, C, D, E, FAR]


def write(folder, metro=METRO, ground=GROUND):
    """Файлы данных сети в папке folder в том виде, в каком их пишет сборка данных."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, data in (("metro.json.gz", metro), ("ground.json.gz", ground)):
        with gzip.open(folder / name, "wt", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False)
    return folder
