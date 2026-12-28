"""Maakt van de open data van NDW twee kleine bestanden voor Navi45: laadpunten en wegafsluitingen.

    python verkeer.py --laadpunten charging_point_locations.geojson.gz \
        --afsluitingen planningsfeed_wegwerkzaamheden_en_evenementen.xml.gz --uit dist

Beide bestanden zijn JSON, ingepakt als kale deflate; iOS pakt dat uit met `NSData.decompressed(using: .zlib)`.
Coördinaten zijn hele getallen (graden x 100.000). In een rij staat steeds het verschil met de vorige: dat pakt kleiner in.

Een afsluiting telt alleen als hij geldt voor een gewone auto op de rijbaan. `beide` is 1 als de weg in beide richtingen
dicht is, anders is alleen de richting van de lijn dicht.
"""
import argparse
import datetime
import gzip
import json
import re
import sys
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path

FORMAT = 1
DAYS_AHEAD = 3
# Minder dan dit wijst op een kapotte bron. Dan blijft het vorige bestand online.
FEWEST_CHARGERS = 20_000
FEWEST_CLOSURES = 100

TYPE2_SOCKET, TYPE2_CABLE, HOUSEHOLD = 1, 2, 4
NETHERLANDS = (50.7, 53.6, 3.3, 7.3)
NOT_THE_ROAD = re.compile(r"fiets|rijwiel|voetpad|voetganger|trottoir|stoep|parkeer", re.I)
THE_ROAD = re.compile(r"rijbaan|rijweg|autoverkeer|doorgaand", re.I)


def deltas(values):
    previous = 0
    result = []
    for value in values:
        result.append(value - previous)
        previous = value
    return result


def in_netherlands(latitude, longitude):
    south, north, west, east = NETHERLANDS
    return south <= latitude <= north and west <= longitude <= east


def plug(connector):
    kind = connector.get("connector_type") or ""
    if kind == "IEC_62196_T2":
        return TYPE2_CABLE if connector.get("connector_format") == "CABLE" else TYPE2_SOCKET
    return HOUSEHOLD if kind in ("DOMESTIC_E", "DOMESTIC_F") else 0


def tidy(address):
    """Zet een huisnummer dat voorop staat achter de straat, en haalt een tijd weg die een rekenblad er ooit van maakte."""
    address = re.sub(r"^\d{1,2}:\d\d [AP]M ", "", address.strip())
    # Alleen als er verder geen cijfer in staat: "1e Maasveldstraat 4" en "17 Oktoberplein 6" kloppen al.
    match = re.fullmatch(r"(?!\d+(?:e|de|ste)\b)(\d{1,4}[A-Za-z]?(?:-\d{1,3})?),? ([^\d,]+)", address)
    return f"{match[2]} {match[1]}" if match else address


def chargers(geojson, made):
    """Alleen punten met een Type 2-aansluiting of een gewoon stopcontact; snelladers passen niet op een brommobiel."""
    rows = {}
    for feature in geojson["features"]:
        geometry = feature.get("geometry") or {}
        if geometry.get("type") != "Point":
            continue
        longitude, latitude = geometry["coordinates"][:2]
        if not in_netherlands(latitude, longitude):
            continue
        properties = feature["properties"]
        usable = [(plug(item), item) for item in properties.get("availabilities") or []]
        usable = [(mask, item) for mask, item in usable if mask]
        if not usable:
            continue
        key = (round(latitude * 1e5), round(longitude * 1e5))
        row = rows.setdefault(key, {"plugs": 0, "count": 0, "kw": 0, "operator": "", "address": ""})
        for mask, item in usable:
            row["plugs"] |= mask
            row["count"] += item.get("total") or 1
            row["kw"] = max(row["kw"], round((item.get("power_max") or 0) / 1000))
        row["operator"] = row["operator"] or (properties.get("operator_name") or "").strip()
        row["address"] = row["address"] or tidy(properties.get("address") or "")

    # Van zuid naar noord in stroken: buren staan bij elkaar en dat pakt klein in.
    keys = sorted(rows, key=lambda key: (key[0] // 2_000, key[1]))
    operators = sorted({rows[key]["operator"] for key in keys})
    index = {name: number for number, name in enumerate(operators)}
    return {
        "format": FORMAT,
        "made": int(made.timestamp()),
        "lat": deltas(key[0] for key in keys),
        "lon": deltas(key[1] for key in keys),
        "plugs": [rows[key]["plugs"] for key in keys],
        "count": [rows[key]["count"] for key in keys],
        "kw": [rows[key]["kw"] for key in keys],
        "operator": [index[rows[key]["operator"]] for key in keys],
        "operators": operators,
        "address": [rows[key]["address"] for key in keys],
    }


def tag(element):
    return element.tag.rsplit("}", 1)[-1]


def texts(element, name):
    return [item.text.strip() for item in element.iter() if tag(item) == name and item.text and item.text.strip()]


def minutes(text):
    return int(datetime.datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp() // 60)


def periods(record, start, end):
    """De tijden waarop de weg dicht is, in minuten sinds 1970, voor zover ze tussen `start` en `end` vallen."""
    found = []
    for item in record.iter():
        if tag(item) == "validPeriod":
            found.append((texts(item, "startOfPeriod"), texts(item, "endOfPeriod")))
    # Losse tijden gelden alleen binnen de looptijd van de hele afsluiting.
    overall_start, overall_end = texts(record, "overallStartTime"), texts(record, "overallEndTime")
    if overall_start:
        start = max(start, minutes(overall_start[0]))
    if overall_end:
        end = min(end, minutes(overall_end[0]))
    if not found:
        found.append(([], []))
    result = []
    for begins, ends in found:
        first = max(start, minutes(begins[0]) if begins else start)
        last = min(end, minutes(ends[0]) if ends else end)
        if first < last:
            result.append((first, last))
    return tuple(sorted(set(result)))


def is_for_cars(record):
    vehicles = texts(record, "vehicleType")
    if vehicles and not {"car", "anyVehicle"} & set(vehicles):
        return False
    comments = " ".join(
        value for item in record if tag(item) == "generalPublicComment" for value in texts(item, "value"))
    return not NOT_THE_ROAD.search(comments) or bool(THE_ROAD.search(comments))


def line(record):
    positions = [text for text in texts(record, "posList")]
    if len(positions) != 1:
        return ()
    numbers = [float(number) for number in positions[0].split()]
    points = []
    for latitude, longitude in zip(numbers[::2], numbers[1::2]):
        if not in_netherlands(latitude, longitude):
            return ()
        point = (round(latitude * 1e5), round(longitude * 1e5))
        if not points or points[-1] != point:
            points.append(point)
    return tuple(points) if len(points) > 1 else ()


def closures(file, made):
    start = int(made.timestamp() // 60)
    end = start + DAYS_AHEAD * 24 * 60
    # Per lijn en tijd of hij in één of in beide richtingen dicht is.
    found = {}
    for _, situation in ET.iterparse(file):
        if tag(situation) != "situation":
            continue
        records = {}
        for record in situation:
            if tag(record) != "situationRecord":
                continue
            kind = (texts(record, "roadOrCarriagewayOrLaneManagementType") or [""])[0]
            if kind not in ("roadClosed", "carriagewayClosures") or not is_for_cars(record):
                continue
            points, times = line(record), periods(record, start, end)
            if points and times:
                records[record.get("id")] = (kind, points, times, (texts(record, "value") or [""])[0])
        for identifier, (kind, points, times, source) in records.items():
            base, _, direction = identifier.rpartition("_")
            if direction in ("AB", "BA"):
                other = records.get(f"{base}_{'BA' if direction == 'AB' else 'AB'}")
                both = other is not None and other[2] == times
                if both and direction == "BA" and other[1] == points[::-1]:
                    continue
            else:
                both = kind == "roadClosed"
            key = (points, times)
            found[key] = (both or found.get(key, (False,))[0], source)
        situation.clear()

    sources = sorted({source for _, source in found.values()})
    index = {name: number for number, name in enumerate(sources)}
    return {
        "format": FORMAT,
        "made": int(made.timestamp()),
        "until": end * 60,
        "sources": sources,
        "closures": [
            {
                "both": int(both),
                "source": index[source],
                "lat": deltas(point[0] for point in points),
                "lon": deltas(point[1] for point in points),
                "times": deltas(moment for period in times for moment in period),
            }
            for (points, times), (both, source) in sorted(found.items())
        ],
    }


def pack(content):
    data = json.dumps(content, ensure_ascii=False, separators=(",", ":")).encode()
    packer = zlib.compressobj(9, zlib.DEFLATED, -15)
    return packer.compress(data) + packer.flush()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--laadpunten", type=Path, required=True)
    parser.add_argument("--afsluitingen", type=Path, required=True)
    parser.add_argument("--uit", type=Path, default=Path("dist"))
    options = parser.parse_args()
    made = datetime.datetime.now(datetime.timezone.utc)

    with gzip.open(options.laadpunten) as file:
        points = chargers(json.load(file), made)
    with gzip.open(options.afsluitingen) as file:
        roads = closures(file, made)
    print(f"{len(points['lat'])} laadpunten, {len(roads['closures'])} afsluitingen, "
          f"waarvan {sum(item['both'] for item in roads['closures'])} in beide richtingen")
    if len(points["lat"]) < FEWEST_CHARGERS or len(roads["closures"]) < FEWEST_CLOSURES:
        sys.exit("Te weinig gegevens; de vorige bestanden blijven staan.")

    options.uit.mkdir(parents=True, exist_ok=True)
    for name, content in (("laadpunten.bin", points), ("afsluitingen.bin", roads)):
        data = pack(content)
        (options.uit / name).write_bytes(data)
        print(f"{name}: {len(data) / 1000:.0f} kB")


if __name__ == "__main__":
    main()
