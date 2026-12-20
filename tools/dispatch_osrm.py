"""Build the bundled directional cache using a local OSRM instance, one profile per run."""
import argparse
import csv
import gzip
import json
from itertools import permutations
from pathlib import Path

import httpx

from planner.kernel.route_geometry import haversine_km, payload_legs
from planner.paths import DATA_DIR

ROOT = DATA_DIR / "mityago"


def sample_points():
    coords = []
    for name in ("masters", "orders"):
        with (ROOT / f"{name}.csv").open(encoding="utf-8-sig") as file:
            coords.extend((float(row["lat"]), float(row["lon"])) for row in csv.DictReader(file, delimiter=";"))
    # The urgent call offered in Forms.tsx
    coords.append((55.03584, 82.908392))
    return list(dict.fromkeys(coords))


def build(mode: str, server: str):
    places = sample_points()
    legs = []
    with httpx.Client(timeout=12, trust_env=False) as client:
        for i, j in permutations(range(len(places)), 2):
            pair = (places[i], places[j])
            coords = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in pair)
            response = client.get(f"{server}/route/v1/driving/{coords}",
                                  params={"overview": "full", "geometries": "geojson", "steps": "true"})
            response.raise_for_status()
            route = response.json()["routes"][0]
            line = payload_legs(pair, route)[0]
            if not line or max(haversine_km(pair[0], line[0]), haversine_km(pair[1], line[-1])) > .3:
                raise ValueError(f"{mode} endpoint too far from street at {pair}")
            # Delta-coded microdegrees, including the actual OSRM snapping points.
            prev = (0, 0)
            encoded = []
            for lat, lon in line:
                here = round(lat * 1e6), round(lon * 1e6)
                if here != prev:
                    encoded.extend([here[0] - prev[0], here[1] - prev[1]])
                    prev = here
            legs.append([i, j, round(route["distance"]), round(route["duration"]), encoded])
    data = {"mode": mode, "places": places, "legs": legs}
    packed = gzip.compress(json.dumps(data, separators=(",", ":")).encode(), mtime=0)
    (ROOT / f"osrm-{mode}.json.gz").write_bytes(packed)
    print(f"{mode}: {len(legs)} directed legs, {len(packed)} bytes")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("car", "bike", "foot"))
    p.add_argument("--port", type=int, default=5000)
    args = p.parse_args()
    build(args.mode, f"http://127.0.0.1:{args.port}")
