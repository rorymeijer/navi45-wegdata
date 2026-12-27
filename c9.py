"""Wegen met bord C9 die in OpenStreetMap nog niet als verboden staan.

`c9-wegen.csv` is de lijst, met per weg de bron en de datum:
- NDW: een geplaatst C9-bord met een tegenbord op dezelfde weg (zie vergelijk_c9.py);
- Gelderland: een traject dat de provincie zelf gesloten verklaart voor langzaam verkeer.

OpenStreetMap verandert, dus een weg gaat alleen dicht als hij nog bestaat en nog dezelfde naam of hetzelfde nummer heeft.
Wordt een buurt anders onbereikbaar, dan blijft de kortste verbinding open.
"""
import collections
import csv
import math
import re
from pathlib import Path

import osmium

import brommobiel

LIST = Path(__file__).resolve().parent / "c9-wegen.csv"
NAME_KEYS = ("name", "ref", "official_name", "alt_name", "bridge:name", "tunnel:name", "int_ref", "nat_ref")
# Alleen deze wegen maken een buurt. Erven, parkeerplaatsen en losse stukjes van de grote weg zelf tellen niet.
LOCAL = {"residential", "living_street", "unclassified", "tertiary"}
SMALLEST_AREA = 200


def read_list(path=LIST):
    with open(path, newline="", encoding="utf-8") as file:
        return {int(row["osm-weg"]): set(row["namen"].split(" / ")) for row in csv.DictReader(file, delimiter=";")}


def names(tags):
    return {part.strip() for key in NAME_KEYS for part in re.split("[;/]", tags.get(key, "")) if part.strip()}


def keep_open(areas, closed):
    """De wegen die open moeten blijven, omdat een buurt anders losraakt van de rest.

    `areas` geeft per knooppunt de buurt (alleen buurten die ertoe doen), `closed` per weg de lengte en de knooppunten.
    De kortste wegen gaan voor; wat alleen naar een andere verboden weg leidt, vervalt weer.
    """
    parent = {}

    def find(item):
        parent.setdefault(item, item)
        while parent[item] != item:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item

    ends = {way: {areas.get(node, ("los", node)) for node in nodes} for way, (_, nodes) in closed.items()}
    chosen = {}
    for way in sorted(closed, key=lambda way: (closed[way][0], way)):
        if len({find(end) for end in ends[way]}) > 1:
            chosen[way] = ends[way]
            first, *rest = ends[way]
            for end in rest:
                parent[find(end)] = find(first)
    while True:
        uses = collections.Counter(end for group in chosen.values() for end in group)
        dangling = [way for way, group in chosen.items()
                    if sum(end[0] == "buurt" or uses[end] > 1 for end in group) < 2]
        if not dangling:
            return set(chosen)
        for way in dangling:
            del chosen[way]


def way_length(nodes, places):
    total = 0
    for a, b in zip(nodes, nodes[1:]):
        if a in places and b in places:
            (x1, y1), (x2, y2) = places[a], places[b]
            total += math.hypot((x1 - x2) * math.cos(math.radians(y1)), y1 - y2) * 111_320
    return total


def closed_ways(source, listed=None):
    """Geeft de wegen uit de lijst die in deze kaart dicht moeten."""
    listed = read_list() if listed is None else listed
    parent, open_ways, candidates, found = {}, [], {}, set()

    def find(node):
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for way in brommobiel.ways(source):
        tags = {tag.k: tag.v for tag in way.tags}
        if "highway" not in tags or brommobiel.is_useless(tags):
            continue
        nodes = [node.ref for node in way.nodes]
        if way.id in listed:
            found.add(way.id)
            if not listed[way.id] & names(tags):
                print(f"C9-lijst: weg {way.id} heet nu {sorted(names(tags))}, niet {sorted(listed[way.id])}; overgeslagen")
                continue
            if tags.get("microcar") not in brommobiel.ALLOWED and not brommobiel.is_forbidden(tags, "nl"):
                candidates[way.id] = nodes
                continue
        if brommobiel.is_forbidden(tags, "nl") or not is_open(tags):
            continue
        for node in nodes:
            parent.setdefault(node, node)
        for node in nodes[1:]:
            parent[find(node)] = find(nodes[0])
        if tags["highway"] in LOCAL:
            open_ways.append(nodes)
    missing = sorted(set(listed) - found)
    if missing:
        print(f"C9-lijst: {len(missing)} wegen bestaan niet meer: {missing}")

    wanted = {node for nodes in candidates.values() for node in nodes}
    touched = {find(node) for node in wanted if node in parent}
    relevant = [nodes for nodes in open_ways if find(nodes[0]) in touched]
    main_area = collections.Counter(find(nodes[0]) for nodes in relevant).most_common(1)
    main_area = main_area[0][0] if main_area else None
    # De lengte van het hoofdnet doet er niet toe; zo hoeven maar weinig punten te worden opgezocht.
    small = [nodes for nodes in relevant if find(nodes[0]) != main_area]
    places = locations(source, wanted | {node for nodes in small for node in nodes})
    size = collections.Counter({main_area: SMALLEST_AREA})
    for nodes in small:
        size[find(nodes[0])] += way_length(nodes, places)
    areas = {node: ("buurt", find(node)) for node in wanted if node in parent and size[find(node)] >= SMALLEST_AREA}
    closed = {way: (way_length(nodes, places), nodes) for way, nodes in candidates.items()}
    reopened = keep_open(areas, closed)
    for way in sorted(reopened):
        print(f"C9-lijst: weg {way} blijft open ({closed[way][0]:.0f} m), anders raakt een buurt afgesloten")
    print(f"C9-lijst: {len(closed) - len(reopened)} van {len(listed)} wegen dicht", flush=True)
    return set(closed) - reopened


def is_open(tags):
    """Of een auto of bromfiets hier volgens de kaart mag komen."""
    general = tags.get("motor_vehicle", tags.get("vehicle", tags.get("access", "yes")))
    return tags.get("motorcar", general) not in brommobiel.FORBIDDEN


def locations(source, nodes):
    if not nodes:
        return {}
    return {node.id: (node.location.lon, node.location.lat)
            for node in osmium.FileProcessor(str(source), osmium.osm.NODE).with_filter(osmium.filter.IdFilter(nodes))}
