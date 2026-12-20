"""Street detail for the offline map. Input is the OSM city extract from dispatch_network.py."""
import argparse
import gzip
import json
import math
from collections import defaultdict
from html import escape
from itertools import pairwise
from pathlib import Path

import osmium

SIZE = 2560
ZOOM = 14
TYPES = {
    "motorway": 4, "trunk": 4, "primary": 4, "secondary": 3, "tertiary": 3,
    "residential": 2, "living_street": 2, "unclassified": 2, "road": 2,
    "service": 1, "pedestrian": 1, "cycleway": 0, "footway": 0, "path": 0, "steps": 0,
}


def project(p):
    scale = 2 ** ZOOM * SIZE
    return (round((p.lon + 180) * scale / 360),
            round((1 - math.asinh(math.tan(math.radians(p.lat))) / math.pi) * scale / 2))


def draw(segments, labels):
    source = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {SIZE} {SIZE}">']
    for kind, width, colour in [(0, 4, "#d0d9d4"), (1, 8, "#fff"), (2, 14, "#fff"),
                                (3, 21, "#fff"), (4, 24, "#fffdf1")]:
        if segments[kind]:
            source.append(f'<path d="{"".join(segments[kind])}" fill="none" stroke="{colour}" '
                          f'stroke-width="{width}" stroke-linecap="round"/>')
    occupied, used = [], set()
    for rank, length, x, y, angle, name in sorted(labels, reverse=True):
        if name in used or any(math.hypot(ax-x, ay-y) < 585 for ax, ay in occupied):
            continue
        name = name.replace("улица ", "ул. ").replace(" проспект", " пр-т").replace("переулок ", "пер. ")
        if len(name) > 27 or min(x, y, SIZE-x, SIZE-y) < min(500, len(name)*16):
            continue
        source.append(f'<text x="{x}" y="{y}" text-anchor="middle" transform="rotate({angle} {x} {y})" '
                      'fill="#566963" font-family="Arial, sans-serif" font-size="62" '
                      f'stroke="white" stroke-width="12" paint-order="stroke">{escape(name)}</text>')
        occupied.append((x, y))
        used.add(name)
    return "".join(source) + "</svg>"


def build(path: Path):
    tiles = defaultdict(lambda: defaultdict(list))
    labels = defaultdict(list)
    for way in osmium.FileProcessor(str(path)).with_locations().with_filter(osmium.filter.EntityFilter(osmium.osm.WAY)):
        road = way.tags.get("highway", "").removesuffix("_link")
        if road not in TYPES or way.tags.get("area") == "yes":
            continue
        kind, name = TYPES[road], way.tags.get("name")
        line = [project(p) for p in way.nodes]
        for (x0, y0), (x1, y1) in pairwise(line):
            dx, dy = x1-x0, y1-y0
            for i in range((min(x0, x1)-12)//SIZE, (max(x0, x1)+12)//SIZE+1):
                for j in range((min(y0, y1)-12)//SIZE, (max(y0, y1)+12)//SIZE+1):
                    x, y = x0-i*SIZE, y0-j*SIZE
                    key = f"{i}-{j}"
                    tiles[key][kind].append(f"M{x} {y}l{dx} {dy}")
                    if kind >= 2 and name and math.hypot(dx, dy) >= 55:
                        angle = round(math.degrees(math.atan2(dy, dx))+90) % 180-90
                        labels[key].append((kind, math.hypot(dx,dy), x+dx//2, y+dy//2, angle, name))
    return {key: draw(paths, labels[key]) for key, paths in tiles.items()}


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("city", type=Path)
    args.add_argument("output", type=Path)
    config = args.parse_args()
    data = build(config.city)
    config.output.write_bytes(gzip.compress(json.dumps(data, ensure_ascii=False).encode(), mtime=0))
    print(len(data), "tiles")
