"""Сборка данных частотного графа из GTFS метро по OSM и расписания data.mos.ru."""

from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import zipfile
from collections import defaultdict
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from planner.paths import DATA_DIR

OUT_DIR = DATA_DIR / "transit" / "moscow"
WINDOW_MIN = (9 * 60, 17 * 60)
MIN_RUN_MIN = 0.3
LINE_OPENED = {"17": date(2026, 9, 5)}
TRAM_ROUTE_TYPE = "0"
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
METRO_TABLES = ("stops", "routes", "trips", "stop_times", "shapes", "transfers")


def gtfs_tables(path: Path) -> dict[str, list[dict[str, str]]]:
    """Таблицы GTFS из архива как списки строк."""
    with zipfile.ZipFile(path) as archive:
        return {
            name: list(csv.DictReader(io.TextIOWrapper(archive.open(f"{name}.txt"), encoding="utf-8-sig")))
            for name in METRO_TABLES
        }


def trip_stations(tables: dict, parent: dict[str, str]) -> dict[str, list[tuple[int, str, float]]]:
    """Станции каждого рейса по порядку с расстоянием по форме пути."""
    rows = defaultdict(list)
    for row in tables["stop_times"]:
        station = parent[row["stop_id"]] or row["stop_id"]
        rows[row["trip_id"]].append((int(row["stop_sequence"]), station, float(row["shape_dist_traveled"])))
    return {trip: sorted(values) for trip, values in rows.items()}


def trip_shapes(tables: dict) -> dict[str, list[list[float]]]:
    """Формы путей как ломаные из широты и долготы."""
    points = defaultdict(list)
    for row in tables["shapes"]:
        lat, lon = round(float(row["shape_pt_lat"]), 5), round(float(row["shape_pt_lon"]), 5)
        points[row["shape_id"]].append((int(row["shape_pt_sequence"]), lat, lon))
    return {shape: [[lat, lon] for _, lat, lon in sorted(values)] for shape, values in points.items()}


def opened(line: str, day: date) -> bool:
    return LINE_OPENED.get(line, date.min) <= day


def metro(path: Path, day: date) -> dict:
    """Метро, МЦК и МЦД на дату: станции, линии, варианты рейсов, пересадки."""
    tables = gtfs_tables(path)
    stops = {row["stop_id"]: row for row in tables["stops"]}
    parent = {stop_id: row["parent_station"] for stop_id, row in stops.items()}
    routes = {row["route_id"]: row for row in tables["routes"] if opened(row["route_short_name"], day)}
    stations_by_trip = trip_stations(tables, parent)
    shapes = trip_shapes(tables)
    station_index: dict[str, int] = {}
    patterns = []
    for trip in tables["trips"]:
        route = routes.get(trip["route_id"])
        if route is None:
            continue
        sequence = stations_by_trip[trip["trip_id"]]
        patterns.append({
            "line": route["route_short_name"],
            "speed_kmh": float(trip["average_speed"]),
            "stations": [station_index.setdefault(station, len(station_index)) for _, station, _ in sequence],
            "dist_m": [round(distance) for _, _, distance in sequence],
            "shape": shapes[trip["shape_id"]],
        })
    lines = {row["route_short_name"]: [row["route_long_name"], f"#{row['route_color']}"] for row in routes.values()}
    stations = [
        [stop_id, stops[stop_id]["stop_name"], round(float(stops[stop_id]["stop_lat"]), 6),
         round(float(stops[stop_id]["stop_lon"]), 6)]
        for stop_id in station_index
    ]
    transfers = [
        [station_index[row["from_stop_id"]], station_index[row["to_stop_id"]], round(float(row["min_transfer_time"]))]
        for row in tables["transfers"]
        if row["from_stop_id"] in station_index and row["to_stop_id"] in station_index
        and row["from_stop_id"] != row["to_stop_id"]
    ]
    return {"lines": lines, "stations": stations, "patterns": patterns, "transfers": transfers}


def mos_table(folder: Path, dataset: int, columns: list[str]) -> pd.DataFrame:
    """Таблица набора data.mos.ru из архива CSV: разделитель ';', вторая строка заголовка по-русски."""
    path = next(folder.glob(f"{dataset}*.zip"))
    return pd.read_csv(path, sep=";", skiprows=[1], dtype=str, usecols=columns)


def active_trips(folder: Path, day: date) -> pd.DataFrame:
    """Рейсы календарей, которые действуют в день сценария."""
    weekday = WEEKDAYS[day.weekday()]
    calendar = mos_table(folder, 60666, ["Code list of dates", weekday, "Start date of trip", "End date of trip"])
    stamp = int(day.strftime("%Y%m%d"))
    calendar = calendar[
        (calendar[weekday] == "1")
        & (calendar["Start date of trip"].astype(int) <= stamp)
        & (calendar["End date of trip"].astype(int) >= stamp)
    ]
    trips = mos_table(folder, 60665, ["Route code", "Code list of dates", "Trip code", "Direction of trip"])
    return trips[trips["Code list of dates"].isin(set(calendar["Code list of dates"]))]


def ground_stops(folder: Path) -> pd.DataFrame:
    """Остановки с координатами из строки геоданных."""
    stops = mos_table(folder, 60662, ["Stop code", "Stop name", "Geodata"])
    lonlat = stops["Geodata"].str.extract(r"coordinates=\[([0-9.]+), ([0-9.]+)\]").astype(float)
    return pd.DataFrame({
        "stop": stops["Stop code"], "name": stops["Stop name"], "lat": lonlat[1], "lon": lonlat[0],
    }).dropna()


def stop_times(folder: Path, trips: set[str], stops: set[str]) -> pd.DataFrame:
    """Отправления рейсов дня по остановкам в минутах от полуночи."""
    table = mos_table(folder, 60661, ["Trip code", "Departure time", "Stop code", "Number stop"])
    table = table[table["Trip code"].isin(trips) & table["Stop code"].isin(stops)]
    clock = table["Departure time"].str.split(":", expand=True).astype(int)
    return pd.DataFrame({
        "trip": table["Trip code"].values,
        "stop": table["Stop code"].values,
        "seq": table["Number stop"].astype(int).values,
        "t": (clock[0] * 60 + clock[1]).values,
    }).sort_values(["trip", "seq"])


def trip_sequences(times: pd.DataFrame, trips: pd.DataFrame) -> pd.DataFrame:
    """Каждый рейс: маршрут, направление, остановки, времена и первое отправление."""
    grouped = times.groupby("trip", sort=False)
    meta = trips.set_index("Trip code").loc[grouped.size().index]
    table = pd.DataFrame({
        "route": meta["Route code"].values,
        "direction": meta["Direction of trip"].values,
        "stops": grouped["stop"].agg(tuple).values,
        "times": grouped["t"].agg(tuple).values,
        "first": grouped["t"].first().values,
    })
    return table[table["stops"].map(len) >= 2]


def ground_patterns(sequences: pd.DataFrame, routes: pd.DataFrame) -> list[dict]:
    """Варианты маршрутов с интервалом и медианным временем между остановками в дневном окне."""
    start, end = WINDOW_MIN
    number = routes.set_index("Route code")["Number of the route"]
    kind = routes.set_index("Route code")["Type of route"]
    patterns = []
    for (route, _, stops), group in sequences.groupby(["route", "direction", "stops"], sort=False):
        window = group[(group["first"] >= start) & (group["first"] < end)]
        if len(window) < 2:
            continue
        runs = np.median(np.diff(np.array(list(window["times"])), axis=1), axis=0)
        if (runs < 0).any():
            continue
        patterns.append({
            "line": number.get(route, ""),
            "mode": "tram" if kind.get(route) == TRAM_ROUTE_TYPE else "bus",
            "headway_min": round((end - start) / len(window), 2),
            "stops": list(stops),
            "run_min": np.maximum(runs, MIN_RUN_MIN).round(2).tolist(),
        })
    return patterns


def ground(folder: Path, day: date) -> dict:
    """Автобусы и трамваи Москвы на дату в виде частотных вариантов маршрутов."""
    routes = mos_table(folder, 60664, ["Route code", "Number of the route", "Type of route"])
    trips = active_trips(folder, day)
    trips = trips[trips["Route code"].isin(set(routes["Route code"]))]
    stops = ground_stops(folder)
    times = stop_times(folder, set(trips["Trip code"]), set(stops["stop"]))
    patterns = ground_patterns(trip_sequences(times, trips), routes)
    used = list(dict.fromkeys(stop for pattern in patterns for stop in pattern["stops"]))
    index = {stop: i for i, stop in enumerate(used)}
    for pattern in patterns:
        pattern["stops"] = [index[stop] for stop in pattern["stops"]]
    table = stops.drop_duplicates("stop").set_index("stop").loc[used]
    rows = [[stop, row.name, round(row.lat, 6), round(row.lon, 6)] for stop, row in zip(used, table.itertuples())]
    return {"stops": rows, "patterns": patterns}


def write(path: Path, payload: dict) -> None:
    """Сжатый JSON без даты в заголовке gzip, чтобы сборка повторялась байт в байт; файл заменяется целиком."""
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    part = path.with_name(f"{path.name}.part")
    with part.open("wb") as handle, gzip.GzipFile(fileobj=handle, mode="wb", mtime=0) as archive:
        archive.write(raw)
    part.replace(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Сборка частотного графа общественного транспорта")
    parser.add_argument("--metro", type=Path, required=True, help="GTFS метро от Subway Preprocessor (zip)")
    parser.add_argument("--ground", type=Path, required=True, help="папка с архивами data.mos.ru 60661-60666")
    parser.add_argument("--date", type=date.fromisoformat, required=True, help="день сценария, YYYY-MM-DD")
    parser.add_argument("--out", type=Path, default=OUT_DIR)
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    rail, road = metro(args.metro, args.date), ground(args.ground, args.date)
    write(args.out / "metro.json.gz", rail)
    write(args.out / "ground.json.gz", road)
    print(f"метро: линий {len(rail['lines'])}, станций {len(rail['stations'])}, рейсов {len(rail['patterns'])}")
    print(f"наземный: остановок {len(road['stops'])}, вариантов {len(road['patterns'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
