#!/usr/bin/env python3
"""Laat per land zien welke snelle wegen open blijven voor een brommobiel, en welke dicht gaan.

Zo valt een autoweg op die in OpenStreetMap niet als `motorroad` staat. Voorbeeld:
  python snelle_wegen.py kaarten/se.osm.pbf
"""
import sys
from collections import Counter
from pathlib import Path

import osmium

import brommobiel

BIG_ROADS = {"trunk", "primary"}
FAST = 90
SHOWN = 25


def is_fast(tags):
    speed = tags.get("maxspeed", "").split()
    return bool(speed) and speed[0].isdigit() and int(speed[0]) >= FAST


def measure(source, country):
    """Kilometers per wegnummer: (snel en open, open trunk, gesloten). Een weg met twee rijbanen telt dubbel."""
    fast_open, open_trunk, closed = Counter(), Counter(), Counter()
    for way in brommobiel.ways(source).with_locations():
        tags = {tag.k: tag.v for tag in way.tags}
        if tags.get("highway") not in BIG_ROADS:
            continue
        name = f"{tags.get('ref', 'zonder nummer')} ({tags['highway']})"
        if brommobiel.is_forbidden(tags, country):
            closed[name] += osmium.geom.haversine_distance(way.nodes) / 1000
            continue
        if is_fast(tags):
            fast_open[name] += osmium.geom.haversine_distance(way.nodes) / 1000
        if tags["highway"] == "trunk":
            open_trunk[name] += osmium.geom.haversine_distance(way.nodes) / 1000
    return fast_open, open_trunk, closed


def main():
    for path in map(Path, sys.argv[1:]):
        country = path.name.split(".")[0]
        for title, roads in zip((f"snel ({FAST}+) en open", "alle open trunk", "gesloten"), measure(path, country)):
            print(f"{country}: {title}, {sum(roads.values()):.0f} km", flush=True)
            for name, length in roads.most_common(SHOWN):
                print(f"  {length:.0f} km {name}", flush=True)


if __name__ == "__main__":
    main()
