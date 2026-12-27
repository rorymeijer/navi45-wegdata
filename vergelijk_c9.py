"""Vergelijkt de officiële C9-borden van NDW met de wegdata van Nederland. Verandert niets aan de wegdata.

Gebruik: python vergelijk_c9.py <map met uitgepakte tegels> <uitvoer.csv>

Een weg geldt als dicht wanneer auto en bromfiets er allebei niet op mogen, net als in de app. De lijst bevat borden
waar de weg open is en binnen 250 meter ook niet dicht gaat. Een bord met een tegenbord op dezelfde weg is sterker bewijs.
De foto's in de gegevens zijn standaardplaatjes en bewijzen niets. De meeste borden zijn in 2022 voor het laatst gezien.
Bron: NDW, https://docs.ndw.nu/en/data-uitwisseling/interface-beschrijvingen/verkeersborden-api/
"""
import collections
import csv
import json
import math
import re
import sys
import urllib.request

API = "https://data.ndw.nu/api/rest/static-road-data/traffic-signs"
OPEN_USES = {"road", "ramp", "turn_channel"}
MOTOR = ("truck", "car", "bus", "motorcycle", "taxi")
FARM_ONLY = re.compile(r"(ob55|other uitgezonderd (landbouw\S*( voertuigen)?|tractoren|\[\[tractor\]\])|other uitgezonderd\s+\[\[tractor\]\])")


def angle(a, b):
    return abs((a - b + 180) % 360 - 180)


def distance(p, q):
    """Meters tussen twee punten (lengte, breedte); goed genoeg voor een paar kilometer."""
    return math.hypot((p[0] - q[0]) * 111320 * math.cos(math.radians(p[1])), (p[1] - q[1]) * 111320)


def move(p, bearing, metres):
    b = math.radians(bearing)
    return (p[0] + metres * math.sin(b) / (111320 * math.cos(math.radians(p[1]))), p[1] + metres * math.cos(b) / 111320)


def not_applicable(sign):
    """De reden waarom een bord hier niet geldt voor een brommobiel, of None."""
    for exemption in (sign.get("conditions") or {}).get("exemptions") or []:
        if "microcar" in (exemption.get("vehicleType") or []):
            return "brommobiel uitgezonderd"
    extra = sign.get("supplementarySigns") or []
    if not extra:
        return None
    text = " ".join(f"{s.get('signCode') or ''} {s.get('text') or ''}" for s in extra).lower()
    if re.search(r"brom+\w*[bnl]\w*e?l|ob65", text):
        return "brommobiel uitgezonderd"
    if "ob401" in text or re.search(r"na \d+|\d+ ?m\b", text):
        return "vooraankondiging"
    return None if FARM_ONLY.fullmatch(text.strip()) else "ander onderbord"


def is_closed(edge):
    access = edge["edge"]["access"]
    return not (access["car"] or access["moped"])


def names(edge):
    return set(edge["edge_info"].get("names") or [])


def in_direction(edges, bearing):
    """Wegen binnen 30 meter in de rijrichting van het bord, dichtstbijzijnde eerst."""
    found = [e for e in edges
             if e["edge"]["classification"]["use"] in OPEN_USES and any(e["edge"]["access"][k] for k in MOTOR)
             and angle(e["heading"], bearing) <= 50 and e["distance"] <= 30]
    return sorted(found, key=lambda e: e["distance"])


def classify(sign, edges):
    """Geeft de soort en de wegen waarop het bord kan slaan."""
    reason = not_applicable(sign)
    if reason:
        return reason, []
    if sign.get("bearing") is None:
        return "geen richting", []
    roads = in_direction(edges, sign["bearing"])
    if not roads:
        return "geen weg in rijrichting", []
    if roads[0]["edge"]["classification"]["classification"] == "motorway":
        return "snelweg", roads
    if is_closed(roads[0]):
        return "al dicht", roads
    return ("dichte weg ernaast" if any(map(is_closed, roads)) else "open"), roads


def has_opposite(row, others):
    own = names(row["roads"][0])
    return any(o is not row and own & names(o["roads"][0]) and 100 < distance(o["xy"], row["xy"]) < 6000
               and angle(o["sign"]["bearing"], row["sign"]["bearing"]) > 120 for o in others)


def fetch(version, extra=""):
    # Let op: de parameter heet rvvCode. Bij een andere spelling stuurt NDW alle borden van Nederland.
    with urllib.request.urlopen(f"{API}/{version}/current-state?rvvCode=C9{extra}", timeout=120) as response:
        return json.load(response)["features"]


def locate(actor, points, radius, cutoff):
    result = []
    for i in range(0, len(points), 20):
        locations = [{"lat": y, "lon": x, "radius": radius, "search_cutoff": cutoff} for x, y in points[i:i + 20]]
        answer = actor.locate(json.dumps({"locations": locations, "costing": "none", "verbose": True}))
        result += [place["edges"] or [] for place in json.loads(answer)]
    return result


def mark_closed_ahead(actor, rows):
    """Het bord staat soms net voor het punt waar de kaart de weg al dicht heeft."""
    steps = [(row, metres) for row in rows for metres in (40, 90, 160, 250)]
    points = [move((r["roads"][0]["correlated_lon"], r["roads"][0]["correlated_lat"]), r["roads"][0]["heading"], m)
              for r, m in steps]
    for (row, _), edges in zip(steps, locate(actor, points, 30, 40)):
        road = row["roads"][0]
        same = [e for e in edges if names(road) & names(e) and angle(e["heading"], road["heading"]) <= 60]
        if same and is_closed(min(same, key=lambda e: e["distance"])):
            row["ahead"] = True


def main(tiles, target):
    import valhalla
    config = valhalla.get_config(tile_extract="", tile_dir=tiles, verbose=False)
    config["mjolnir"].pop("tile_extract", None)
    actor = valhalla.Actor(config)
    signs = fetch("v5")
    extra = {f["id"]: f["properties"] for f in fetch("v4", "&status=PLACED")}
    rows = []
    for sign, edges in zip(signs, locate(actor, [s["geometry"]["coordinates"] for s in signs], 40, 60)):
        kind, roads = classify(sign["properties"], edges)
        rows.append({"id": sign["id"], "xy": sign["geometry"]["coordinates"], "sign": sign["properties"],
                     "kind": kind, "roads": roads, "ahead": False})
    print(collections.Counter(r["kind"] for r in rows).most_common())
    candidates = [r for r in rows if r["kind"] == "open"]
    mark_closed_ahead(actor, candidates)
    missing = [r for r in candidates if not r["ahead"]]
    known = [r for r in rows if r["roads"]]
    with open(target, "w", newline="", encoding="utf-8-sig") as file:
        writer = csv.writer(file, delimiter=";")
        writer.writerow(["gemeente", "straat", "namen in kaart", "soort weg", "tegenbord", "laatst gezien", "breedte",
                         "lengte", "rijrichting", "osm-weg", "bord-id"])
        for row in missing:
            row["pair"] = has_opposite(row, known)
            road, info = row["roads"][0], extra.get(row["id"], {})
            writer.writerow([row["sign"].get("countyName"), info.get("roadName"), " / ".join(sorted(names(road))),
                             road["edge"]["classification"]["classification"], "ja" if row["pair"] else "nee",
                             info.get("lastSeenOn"), row["xy"][1], row["xy"][0], row["sign"]["bearing"],
                             road["edge_info"]["way_id"], row["id"]])
    ways = {r["roads"][0]["edge_info"]["way_id"] for r in missing}
    strong = {r["roads"][0]["edge_info"]["way_id"] for r in missing if r["pair"]}
    print(f"ontbreekt: {len(missing)} borden op {len(ways)} wegen; met tegenbord "
          f"{sum(r['pair'] for r in missing)} borden op {len(strong)} wegen")


if __name__ == "__main__":
    main(*sys.argv[1:])
