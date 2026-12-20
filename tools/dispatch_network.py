"""Offline data preparation for Novosibirsk. Requires pyosmium, not needed at runtime.

python tools/dispatch_network.py region.osm.pbf city.osm.pbf data/mityago/streets.npz
The input and output map data are © OpenStreetMap contributors, ODbL 1.0.
"""
import argparse
from itertools import pairwise
from pathlib import Path

import numpy as np
import osmium

CAR, BIKE, FOOT = 1, 2, 4
SPEED = {"motorway": 85, "trunk": 65, "primary": 51, "secondary": 42, "tertiary": 34,
         "unclassified": 27, "residential": 24, "living_street": 13, "service": 10, "road": 22}
TRAILS = {"cycleway", "footway", "path", "pedestrian", "steps", "track", "bridleway"}
BLOCKED = {"no", "private", "agricultural", "forestry", "customers", "permit"}
YES = {"yes", "designated", "permissive", "official", "destination"}
ONEWAY = {"yes", "true", "1"}


def directions(tags):
    """Lightweight offline fallback. The OSRM profiles handle full turn rules."""
    kind = tags.get("highway", "")
    base = kind.removesuffix("_link")
    if base not in SPEED and base not in TRAILS or tags.get("area") == "yes":
        return 0, 0, 0
    public = tags.get("access") not in BLOCKED
    motor = tags.get("motorcar", tags.get("motor_vehicle", tags.get("vehicle")))
    walk, bike = tags.get("foot"), tags.get("bicycle")
    foot_ok = walk in YES or (public and base not in {"motorway", "trunk", "cycleway"}
                              and walk not in BLOCKED)
    bike_ok = bike in YES or (public and base not in {"motorway", "trunk", "steps", "footway"}
                              and bike not in BLOCKED | {"dismount"} and tags.get("vehicle") not in BLOCKED)
    car_ok = base in SPEED and (motor in YES or public and motor not in BLOCKED)
    road = tags.get("oneway", "yes" if base == "motorway" or tags.get("junction") == "roundabout" else "no")
    modes = ((CAR, car_ok, road), (BIKE, bike_ok, tags.get("oneway:bicycle", road)),
             (FOOT, foot_ok, tags.get("oneway:foot", "no")))
    forward = sum(mode for mode, allowed, direction in modes if allowed and direction != "-1")
    reverse = sum(mode for mode, allowed, direction in modes if allowed and direction not in ONEWAY)
    return forward, reverse, SPEED.get(base, 0)


class City(osmium.SimpleHandler):
    def __init__(self, writer):
        super().__init__()
        self.writer = writer
        self.nodes = {}
        self.used = {}
        self.ways = set()
        self.barriers = set()
        self.edges = []

    def node(self, node):
        lat, lon = node.location.lat, node.location.lon
        if 54.93 <= lat <= 55.116 and 82.745 <= lon <= 83.089:
            self.nodes[node.id] = (round(lat * 1e6), round(lon * 1e6))
            self.writer.add_node(node)
            if node.tags.get("barrier") in {"bollard", "block", "cycle_barrier", "stile", "bus_trap"}:
                self.barriers.add(node.id)

    def way(self, way):
        if "highway" not in way.tags or not way.nodes or way.nodes[0].ref not in self.nodes:
            return
        ids = [p.ref for p in way.nodes]
        if not all(i in self.nodes for i in ids):
            return
        self.writer.add_way(way)
        self.ways.add(way.id)
        forward, reverse, speed = directions(way.tags)
        if not (forward or reverse):
            return
        for a, b in pairwise(ids):
            if a == b:
                continue
            start = self.used.setdefault(a, len(self.used))
            end = self.used.setdefault(b, len(self.used))
            mask = FOOT | BIKE if a in self.barriers or b in self.barriers else CAR | BIKE | FOOT
            if forward & mask:
                self.edges.append((start, end, forward & mask, speed))
            if reverse & mask:
                self.edges.append((end, start, reverse & mask, speed))

    def relation(self, rel):
        if rel.tags.get("type") == "restriction" and all(
            m.ref in (self.ways if m.type == "w" else self.nodes) for m in rel.members
        ):
            self.writer.add_relation(rel)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("region", "city", "network"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    with osmium.SimpleWriter(str(args.city)) as writer:
        city = City(writer)
        city.apply_file(str(args.region))
    nodes = np.array([city.nodes[k] for k in city.used], dtype=np.int32)
    edges = np.array(city.edges, dtype=np.int32)
    print(f"{len(nodes)} vertices, {len(edges)} directed edges")
    np.savez_compressed(args.network, nodes=nodes.T, edges=edges.T)


if __name__ == "__main__":
    main()
