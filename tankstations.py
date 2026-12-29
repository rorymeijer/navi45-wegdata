#!/usr/bin/env python3
"""Maakt per download van regions.json een lijst met tankstations waar een brommobiel kan komen, uit OpenStreetMap.

    python tankstations.py nl

Het bestand is JSON, ingepakt als kale deflate, net als bij verkeer.py. Coördinaten zijn hele getallen
(graden x 100.000); in een rij staat steeds het verschil met de vorige. Gelezen door FuelStations.swift in de app.
  name    nummer in `names`: merk, naam of eigenaar
  street  nummer in `streets`: de straat, zo nodig de dichtstbijzijnde weg met een naam of nummer
  place   nummer in `places`
  flags   1 = heeft diesel, 2 = heeft geen diesel, 4 = dag en nacht open

Een tankstation langs de snelweg valt af: daar kom je met een brommobiel niet. Dat zien we aan de dichtstbijzijnde weg.
Is die verboden, of hangt hij alleen aan verboden wegen, dan is het tankstation niet bereikbaar.
"""
import argparse
import datetime
import json
import re
from array import array
from pathlib import Path

import numpy as np
import osmium
import shapely

import brommobiel
from verkeer import deltas, pack

FORMAT = 1
DIESEL, NO_DIESEL, DAY_AND_NIGHT = 1, 2, 4
CREDITS = ["© OpenStreetMap-bijdragers"]
CLOSED = {"no", "private", "military", "permit", "emergency", "delivery", "agricultural", "forestry"}
BIG_ROADS = {road + link for road in ("motorway", "trunk", "primary", "secondary", "tertiary") for link in ("", "_link")}
ROADS = BIG_ROADS | {"unclassified", "residential", "living_street", "service", "road"}
# Zo groot is een wegennet minstens als je er kunt rijden. Een verzorgingsplaats langs de snelweg haalt dat niet.
SMALLEST_NETWORK_METERS = 5_000
# Verder dan dit van een weg weten we niet of je er kunt komen.
FARTHEST_METERS = 200
FARTHEST_NAMED_METERS = 100
CELL_DEGREES = 0.005
SAMPLES = 25
FOR_CARS = re.compile(r"fuel:(diesel|GTL|biodiesel|octane|e5|e10|e85)", re.I)
METERS_PER_DEGREE = 111_320


def is_usable(tags):
    """Alleen openbare tankstations voor auto's, dus niet voor boten, vrachtwagens of het eigen wagenpark."""
    if tags.get("access") in CLOSED or tags.get("motorcar") == "no" or tags.get("motor_vehicle") in CLOSED:
        return False
    if tags.get("hgv") == "only" or "aeroway" in tags or any(key.startswith("seamark") for key in tags):
        return False
    sold = {key for key, value in tags.items() if key.startswith("fuel:") and value != "no"}
    # Is er iets bekend, dan moet er diesel of benzine bij zitten: geen plek met alleen gas, waterstof of vrachtwagendiesel.
    return not sold or any(FOR_CARS.match(key) for key in sold)


def is_closed(tags):
    """Of deze weg dicht is voor een auto. Het preciezere verbod gaat voor, en `microcar` gaat overal boven."""
    if tags.get("microcar") in brommobiel.ALLOWED:
        return False
    access = next((tags[key] for key in ("motorcar", "motor_vehicle", "vehicle", "access") if key in tags), "yes")
    return access in CLOSED


def between(start, end):
    """Extra punten op een lang recht stuk, zodat de weg ook halverwege in de buurt van een tankstation ligt."""
    steps = int(max(abs(end[0] - start[0]), abs(end[1] - start[1])) / CELL_DEGREES)
    return [tuple(start[axis] + (end[axis] - start[axis]) * step / (steps + 1) for axis in (0, 1)) for step in range(1, steps + 1)]


def flags(tags):
    result = 0
    if tags.get("fuel:diesel") == "no":
        result |= NO_DIESEL
    elif "fuel:diesel" in tags:
        result |= DIESEL
    if tags.get("opening_hours") == "24/7":
        result |= DAY_AND_NIGHT
    return result


def station(tags, longitude, latitude):
    street = " ".join(filter(None, (tags.get("addr:street") or tags.get("addr:place"), tags.get("addr:housenumber"))))
    return {
        "lon": longitude, "lat": latitude, "flags": flags(tags),
        "name": (tags.get("brand") or tags.get("name") or tags.get("operator") or "").strip(),
        "street": street if tags.get("addr:street") or tags.get("addr:place") else "",
        "place": (tags.get("addr:city") or "").strip(),
    }


def read_stations(source):
    found = []
    processor = (osmium.FileProcessor(str(source)).with_locations().with_areas(osmium.filter.TagFilter(("amenity", "fuel")))
                 .with_filter(osmium.filter.TagFilter(("amenity", "fuel"))))
    for item in processor:
        if not (item.is_node() or item.is_area()):
            continue
        tags = {tag.k: tag.v for tag in item.tags}
        if not is_usable(tags):
            continue
        if item.is_node():
            longitude, latitude = item.lon, item.lat
        else:
            points = [(node.lon, node.lat) for ring in item.outer_rings() for node in ring if node.location.valid()]
            if not points:
                continue
            box = np.array(points)
            longitude, latitude = (box.min(axis=0) + box.max(axis=0)) / 2
        found.append(station(tags, float(longitude), float(latitude)))
    return found


class Roads:
    """Alle openbare wegen, met per weg of een brommobiel er kan komen."""

    def __init__(self, source, country):
        self.names, allowed, lengths = [], array("b"), array("d")
        nodes, ways, longitudes, latitudes = array("q"), array("l"), array("d"), array("d")
        extra = 0
        for way in brommobiel.ways(source).with_locations():
            tags = {tag.k: tag.v for tag in way.tags}
            if tags.get("highway") not in ROADS or is_closed(tags):
                continue
            points = [(node.ref, node.lon, node.lat) for node in way.nodes if node.location.valid()]
            if len(points) < 2:
                continue
            number = len(allowed)
            is_motorway = tags["highway"].startswith("motorway")
            allowed.append(not is_motorway and not brommobiel.is_forbidden(tags, country))
            self.names.append("" if tags["highway"] == "service" else tags.get("name") or tags.get("ref") or "")
            lengths.append(osmium.geom.haversine_distance(way.nodes))
            previous = None
            for ref, longitude, latitude in points:
                for place in between(previous, (longitude, latitude)) if previous else ():
                    # Een eigen nummer, want hier is geen kruising.
                    extra -= 1
                    nodes.append(extra)
                    ways.append(number)
                    longitudes.append(place[0])
                    latitudes.append(place[1])
                nodes.append(ref)
                ways.append(number)
                longitudes.append(longitude)
                latitudes.append(latitude)
                previous = (longitude, latitude)
        self.allowed = np.array(allowed, dtype=bool)
        self.ways = np.array(ways, dtype=np.int64)
        self.points = np.column_stack([np.array(longitudes), np.array(latitudes)])
        self.reachable = self._reachable(np.array(nodes, dtype=np.int64), np.array(lengths))

    def _reachable(self, nodes, lengths):
        """Wegen die open zijn en via open wegen aan een echt wegennet vastzitten."""
        parent = list(range(len(self.allowed)))

        def root(way):
            while parent[way] != way:
                parent[way] = parent[parent[way]]
                way = parent[way]
            return way

        is_open = self.allowed[self.ways]
        nodes, ways = nodes[is_open], self.ways[is_open]
        order = np.argsort(nodes, kind="stable")
        nodes, ways = nodes[order], ways[order]
        shared = (nodes[1:] == nodes[:-1]) & (ways[1:] != ways[:-1])
        for first, second in zip(ways[:-1][shared].tolist(), ways[1:][shared].tolist()):
            parent[root(first)] = root(second)
        roots = np.array([root(way) for way in range(len(parent))], dtype=np.int64)
        totals = np.bincount(roots, weights=lengths * self.allowed, minlength=len(parent))
        return self.allowed & (totals[roots] >= SMALLEST_NETWORK_METERS) if len(parent) else self.allowed

    def near(self, stations):
        """Alleen de wegen in de buurt van een tankstation, met hun lijn in graden."""
        def cells(points):
            return np.floor(np.asarray(points) / CELL_DEGREES).astype(np.int64) @ np.array([1_000_000, 1])

        wanted = {int(cell) + column * 1_000_000 + row
                  for cell in cells([(item["lon"], item["lat"]) for item in stations]) for column in (-1, 0, 1) for row in (-1, 0, 1)}
        chosen = np.unique(self.ways[np.isin(cells(self.points), np.array(sorted(wanted)))])
        # De punten van een weg staan achter elkaar.
        starts, ends = np.searchsorted(self.ways, chosen, "left"), np.searchsorted(self.ways, chosen, "right")
        return chosen, [self.points[start:end] for start, end in zip(starts, ends)]


def reachable_stations(stations, roads):
    """Houdt de tankstations over waar je mag komen, en vult een ontbrekende straat aan."""
    if not stations or not len(roads.ways):
        return []
    chosen, lines = roads.near(stations)
    if not len(chosen):
        return []
    # Meters in plaats van graden; de schaal klopt rond de breedtegraad van het tankstation zelf.
    result = []
    tree = shapely.STRtree([shapely.LineString(line) for line in lines])
    for item in stations:
        scale = np.array([METERS_PER_DEGREE * np.cos(np.radians(item["lat"])), METERS_PER_DEGREE])
        here = np.array([item["lon"], item["lat"]])
        reach = FARTHEST_METERS / scale
        nearby = tree.query(shapely.box(*(here - reach), *(here + reach)))
        distances = sorted(
            (shapely.distance(shapely.LineString((lines[index] - here) * scale), shapely.Point(0, 0)), not roads.reachable[chosen[index]], index)
            for index in nearby.tolist())
        distances = [entry for entry in distances if entry[0] <= FARTHEST_METERS]
        if not distances or distances[0][1]:
            continue
        if not item["street"]:
            item["street"] = next((roads.names[chosen[index]] for meters, closed, index in distances
                                   if not closed and meters <= FARTHEST_NAMED_METERS and roads.names[chosen[index]]), "")
        result.append(item)
    return result


def table(stations, made):
    rows = {}
    for item in stations:
        # Soms staat een tankstation als punt en als vlak in de kaart. Binnen zo'n 30 meter is het dezelfde.
        rows.setdefault((round(item["lat"] * 1e5), round(item["lon"] * 1e5)), item)
    kept = {}
    for key in sorted(rows):
        close = [other for row in (-1, 0, 1) for column in (-1, 0, 1)
                 for other in kept.get((key[0] // 30 + row, key[1] // 40 + column), [])
                 if abs(other[0] - key[0]) <= 30 and abs(other[1] - key[1]) <= 40
                 and (rows[other]["name"] == rows[key]["name"] or not rows[other]["name"] or not rows[key]["name"])]
        if close:
            first = rows[close[0]]
            for field in ("name", "street", "place"):
                first[field] = first[field] or rows[key][field]
            first["flags"] |= rows[key]["flags"]
            continue
        kept.setdefault((key[0] // 30, key[1] // 40), []).append(key)
    # Van zuid naar noord in stroken: buren staan bij elkaar en dat pakt klein in.
    keys = sorted((key for group in kept.values() for key in group), key=lambda key: (key[0] // 2_000, key[1]))
    result = {
        "format": FORMAT,
        "made": int(made.timestamp()),
        "lat": deltas(key[0] for key in keys),
        "lon": deltas(key[1] for key in keys),
        "flags": [rows[key]["flags"] for key in keys],
    }
    for field in ("name", "street", "place"):
        values = sorted({rows[key][field] for key in keys})
        index = {value: number for number, value in enumerate(values)}
        result[field] = [index[rows[key][field]] for key in keys]
        result[field + "s"] = values
    return result


def make(source, region, country, version, out, work):
    """Zet het bestand voor één download klaar. Geeft het aantal tankstations terug."""
    from build import run
    from offline import entry

    small = work / f"{region}-tanken.osm.pbf"
    run("osmium", "tags-filter", "--no-progress", "--overwrite", "-o", small, source,
        "nwr/amenity=fuel", "w/highway=" + ",".join(sorted(ROADS)))
    found = read_stations(small)
    roads = Roads(small, country)
    small.unlink()
    kept = reachable_stations(found, roads)
    content = table(kept, datetime.datetime.now(datetime.timezone.utc))
    count = len(content["lat"])
    print(f"{region}: {len(kept)} van {len(found)} tankstations bereikbaar, {count} zonder dubbele", flush=True)
    print(f"{region}: {sum(not item['name'] for item in kept)} zonder naam, {sum(not item['street'] for item in kept)} zonder straat, "
          f"{sum(item['flags'] & DAY_AND_NIGHT > 0 for item in kept)} dag en nacht open", flush=True)
    # Een steekproef van wat afvalt en wat blijft, om na te kijken op de kaart.
    names = {id(item) for item in kept}
    for title, items in (("valt af", [item for item in found if id(item) not in names]), ("blijft", kept)):
        for item in items[::max(1, len(items) // SAMPLES)][:SAMPLES]:
            print(f"  {title}: {item['lat']:.5f},{item['lon']:.5f} {item['name']} | {item['street']} | {item['place']}", flush=True)
    if count:
        target = work / f"{region}.tanken"
        target.write_bytes(pack(content))
        print(f"{region}: tankstations {target.stat().st_size / 1000:.0f} kB", flush=True)
        entry(target, region, "fuel", version, CREDITS, out)
    return count


def main():
    from build import HERE
    from kaart import fetch_map, find

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("id")
    parser.add_argument("--version", default=datetime.date.today().strftime("%Y.%m.%d"))
    parser.add_argument("--work", type=Path, default=HERE / "work")
    parser.add_argument("--out", type=Path, default=HERE / "dist")
    args = parser.parse_args()
    args.work.mkdir(parents=True, exist_ok=True)
    args.out.mkdir(parents=True, exist_ok=True)
    country, download = find(args.id)
    make(fetch_map(download, args.work), args.id, country["country"], args.version, args.out, args.work)


if __name__ == "__main__":
    main()
