#!/usr/bin/env python3
"""Laat zien bij hoeveel wegen de maximumsnelheid bekend is, en hoe ver een langzaam voertuig komt.

In de VS hangt het van de limiet per weg af of een low-speed vehicle er mag rijden. Voorbeeld:
  python snelheden.py kaarten/us-fl.osm.pbf
"""
import sys
from collections import Counter, defaultdict
from pathlib import Path

import osmium

import brommobiel

SHOWN = 15


def measure(source, country):
    """Kilometers per wegsoort en limiet, en de losse stukken open weg als (kilometers, (breedte, lengte)), grootste eerst."""
    limit = brommobiel.MAX_ROAD_SPEED[country]
    table, parent, lengths, places = defaultdict(Counter), {}, Counter(), {}

    def root(node):
        parent.setdefault(node, node)
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for way in brommobiel.ways(source).with_locations():
        tags = {tag.k: tag.v for tag in way.tags}
        if "highway" not in tags or brommobiel.is_useless(tags):
            continue
        length = osmium.geom.haversine_distance(way.nodes) / 1000
        speed = brommobiel.speed_limit(tags)
        group = "zonder limiet" if speed is None else f"tot en met {limit}" if speed <= limit else f"boven {limit}"
        table[tags["highway"]][group] += length
        if brommobiel.is_forbidden(tags, country) or tags.get("access") in brommobiel.FORBIDDEN:
            continue
        nodes = [node.ref for node in way.nodes]
        first = root(nodes[0])
        for node in nodes[1:]:
            parent[root(node)] = first
        lengths[nodes[0]] += length
        places[nodes[0]] = (round(way.nodes[0].lat, 3), round(way.nodes[0].lon, 3))

    pieces, where = Counter(), {}
    for node, length in lengths.items():
        pieces[root(node)] += length
        where.setdefault(root(node), places[node])
    return table, [(length, where[node]) for node, length in pieces.most_common()]


def main():
    for path in map(Path, sys.argv[1:]):
        country = path.name.split(".")[0]
        table, pieces = measure(path, country)
        for road, groups in sorted(table.items(), key=lambda item: -sum(item[1].values())):
            total = sum(groups.values())
            print(f"{country}: {road} {total:.0f} km, " +
                  ", ".join(f"{group} {100 * length / total:.0f}%" for group, length in sorted(groups.items())), flush=True)
        total = sum(length for length, _ in pieces) or 1
        print(f"{country}: {total:.0f} km open in {len(pieces)} losse stukken; "
              f"{100 * sum(length for length, _ in pieces if length >= 100) / total:.0f}% zit in stukken van 100 km of meer")
        for length, place in pieces[:SHOWN]:
            print(f"  {length:.0f} km rond {place[0]}, {place[1]}")


if __name__ == "__main__":
    main()
