#!/usr/bin/env python3
"""Maakt per download van regions.json een adresbestand, zodat Navi45 zonder internet adressen vindt.

Voorbeeld:
  python adressen.py --only nl,be --out dist --release 2026-12-16.0

De adressen komen uit Overture Maps (https://docs.overturemaps.org/guides/addresses/), dat officiële adreslijsten
bundelt. Waar een open lijst ontbreekt, komen ze uit OpenStreetMap; zie CREDITS.

Indeling van een bestand (alles little endian), gelezen door AddressIndex.swift in de app:
  "N45A", uint32 lengte van de kop, kop in JSON, daarna de blokken op de plaats die de kop noemt.
  plaatsen     tekst: per regel naam TAB genormaliseerde namen, met een | ertussen als er meer zijn
  plaatsinfo   per plaats: int32 lengtegraad, int32 breedtegraad (x 100.000), uint32 aantal adressen
  straatnamen  tekst: per straat een spatie, de genormaliseerde naam en een regeleinde
  straatinfo   per straat: uint32 begin in straatnamen, int32 lengte, int32 breedte, uint32 plaats, uint32 dorp of wijk
  huizen       per CHUNK straten één stuk, ingepakt met deflate
  huizenindex  uint32 begin van elk stuk in huizen, plus het einde
  postcodes    alleen Nederland, oplopend: uint32 postcode, uint32 straat
  vakken       oplopend: uint32 vak, uint32 begin in vakstraten; het laatste paar sluit de lijst af
  vakstraten   uint32 straat
Een stuk van huizen bevat per straat: naam, aantal postcodes en per postcode: postcode, aantal huizen en per huis het
verschil met het vorige nummer, de toevoeging en het verschil met de vorige plek.
"""
import argparse
import json
import re
import struct
import unicodedata
import zlib
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAGIC, FORMAT_VERSION = b"N45A", 1
CHUNK = 128
SCALE = 100_000
# Een vak is 0,01 bij 0,01 graad.
CELL = SCALE // 100
NO_PLACE = 0xFFFFFFFF
# Verder dan dit van een dorp of wijk hoort een straat daar niet bij.
VILLAGE_METERS = 3_000

SPECIAL = str.maketrans({"ß": "ss", "ø": "o", "æ": "ae", "œ": "oe", "ł": "l", "đ": "d", "ð": "d", "þ": "th", "ı": "i"})


def normalize(text):
    """Kleine letters zonder accenten en leestekens. Moet gelijk blijven aan AddressText.normalize in de app."""
    text = unicodedata.normalize("NFKD", text.lower().translate(SPECIAL))
    letters = (c for c in text if not unicodedata.combining(c))
    return " ".join("".join(c if c.isalnum() else " " for c in letters).split())


def tidy(name):
    """Sommige lijsten hebben alleen hoofdletters."""
    name = " ".join(name.split())
    if name.isupper() and len(name) > 3:
        name = re.sub(r"[^\W\d_]+", lambda m: m[0].capitalize() if len(m[0]) > 2 else m[0].lower(), name)
        name = name[:1].upper() + name[1:]
    return name


def house(number, unit):
    """Splitst '12bis' in 12 en 'bis'. Appartementen tellen niet apart; één letter wel, want dat is vaak een eigen huis."""
    match = re.match(r"\s*(\d{1,6})\s*(.*)", number or "")
    if not match:
        return None
    suffix = match[2].strip()
    if not suffix and unit and re.fullmatch(r"[A-Za-z]", unit.strip()):
        suffix = unit.strip()
    return int(match[1]), suffix[:8]


def dutch_postcode(code):
    match = re.fullmatch(r"(\d{4})\s?([A-Za-z]{2})", code or "")
    if not match:
        return None
    a, b = (ord(c) - 65 for c in match[2].upper())
    return int(match[1]) * 676 + a * 26 + b


def cell(x, y):
    """Vaknummer: 36.000 vakken per rij, van -180 graden af."""
    return (y // CELL + 9_000) * 36_000 + x // CELL + 18_000


def varint(value, out):
    while value > 127:
        out.append(value & 127 | 128)
        value >>= 7
    out.append(value)


def signed(value, out):
    varint(value << 1 if value >= 0 else (-value << 1) - 1, out)


def text(value, out):
    data = value.encode()
    varint(len(data), out)
    out += data


def far_apart(first, second):
    return abs(first[0] - second[0]) > 600 or abs(first[1] - second[1]) > 400


def split_streets(houses):
    """In een gemeente kunnen twee straten hetzelfde heten. Dan staat een nummer er dubbel, ver uit elkaar."""
    seen = {}
    for number, suffix, x, y, code in houses:
        other = seen.setdefault((number, suffix), (x, y, code))
        if other[2] != code and far_apart(other, (x, y)):
            groups = defaultdict(list)
            for entry in houses:
                groups[entry[4]].append(entry)
            return list(groups.values())
    return [houses]


class Villages:
    """Zoekt het dichtstbijzijnde dorp of de dichtstbijzijnde stad."""

    def __init__(self, villages):
        self.cells = defaultdict(list)
        for index, x, y in villages:
            self.cells[x // 5_000, y // 5_000].append((index, x, y))

    def nearest(self, x, y):
        best, result = VILLAGE_METERS ** 2, NO_PLACE
        for cx in range(x // 5_000 - 1, x // 5_000 + 2):
            for cy in range(y // 5_000 - 1, y // 5_000 + 2):
                for index, vx, vy in self.cells.get((cx, cy), ()):
                    distance = ((vx - x) * 0.7) ** 2 + ((vy - y) * 1.11) ** 2
                    if distance < best:
                        best, result = distance, index
        return result


def write_index(streets, villages, country, target, sources=(), date="", roads=()):
    """`streets` geeft (plaats, straat, [(nummer, toevoeging, x, y, postcode)]), gesorteerd op plaats.

    `villages` is een lijst van (naam, x, y, inwoners). `roads` geeft (straat, x, y) van wegen; daarvan komt alleen
    in het bestand wat nog geen adres heeft.
    """
    place_names, place_info, place_ids = [], [], {}
    # Per gemeente hoe vaak welk dorp het dichtst bij is, en waar elke straatnaam al voorkomt.
    neighbours, present = defaultdict(Counter), defaultdict(list)

    def place(name, x, y, count):
        key = normalize(name)
        if not key:
            return NO_PLACE
        # Dezelfde naam ver weg is een andere plaats.
        for index in place_ids.get(key, ()):
            info = place_info[index]
            if abs(info[0] - x) < 15_000 and abs(info[1] - y) < 10_000:
                info[2] += count
                return index
        place_names.append((name, key))
        place_info.append([x, y, count])
        place_ids.setdefault(key, []).append(len(place_names) - 1)
        return len(place_names) - 1

    known = [(place(name, x, y, 0), x, y) for name, x, y, _ in villages]
    nearby = Villages([entry for entry in known if entry[0] != NO_PLACE])

    names, info, chunks, offsets = bytearray(), bytearray(), bytearray(), [0]
    postcodes, cells, chunk, total, count = [], defaultdict(set), bytearray(), 0, 0

    def flush():
        packer = zlib.compressobj(9, zlib.DEFLATED, -15)
        chunks.extend(packer.compress(bytes(chunk)) + packer.flush())
        offsets.append(len(chunks))
        chunk.clear()

    for town, street, houses in streets:
        key = normalize(street)
        if not key:
            continue
        for group in split_streets(houses):
            group = sorted(set(group), key=lambda h: (h[4], h[0], h[1], h[2], h[3]))
            xs, ys = sorted(h[2] for h in group), sorted(h[3] for h in group)
            middle = xs[len(xs) // 2], ys[len(ys) // 2]
            # Een plek op de straat zelf, niet midden in een bocht.
            x, y = min(((h[2], h[3]) for h in group), key=lambda p: abs(p[0] - middle[0]) + abs(p[1] - middle[1]))
            town_id = place(town, x, y, len(group)) if town else NO_PLACE
            village = nearby.nearest(x, y)
            if town_id == NO_PLACE:
                town_id, village = village, NO_PLACE
            neighbours[town_id][village] += 1
            present[key].extend({(h[2] // 1_000, h[3] // 1_000) for h in group})
            info.extend(struct.pack("<IiiII", len(names), x, y, town_id, village if village != town_id else NO_PLACE))
            names.extend(b" " + key.encode() + b"\n")

            text(street, chunk)
            codes = []
            for entry in group:
                if not codes or codes[-1][0] != entry[4]:
                    codes.append((entry[4], []))
                last = codes[-1][1]
                # Zelfde nummer binnen een paar meter: één ingang is genoeg.
                if last and last[-1][:2] == entry[:2]:
                    continue
                last.append(entry)
            varint(len(codes), chunk)
            px, py = x, y
            for code, entries in codes:
                text(code, chunk)
                varint(len(entries), chunk)
                previous = 0
                for number, suffix, hx, hy, _ in entries:
                    signed(number - previous, chunk)
                    text(suffix, chunk)
                    signed(hx - px, chunk)
                    signed(hy - py, chunk)
                    previous, px, py = number, hx, hy
                    cells[cell(hx, hy)].add(count)
                    total += 1
                if country == "nl" and (value := dutch_postcode(code)) is not None:
                    postcodes.append((value, count))
            count += 1
            if count % CHUNK == 0:
                flush()

    for street, x, y in roads:
        key = normalize(street)
        square = x // 1_000, y // 1_000
        # Een weg loopt vaak door waar geen huizen staan; tot een paar kilometer is het dezelfde.
        if not key or any(abs(square[0] - px) <= 3 and abs(square[1] - py) <= 2 for px, py in present[key]):
            continue
        present[key].append(square)
        info.extend(struct.pack("<IiiII", len(names), x, y, nearby.nearest(x, y), NO_PLACE))
        names.extend(b" " + key.encode() + b"\n")
        text(street, chunk)
        varint(0, chunk)
        cells[cell(x, y)].add(count)
        count += 1
        if count % CHUNK == 0:
            flush()
    if chunk:
        flush()

    # De gemeente 's-Gravenhage is de plaats Den Haag: toon één naam, maar vind hem onder allebei.
    known_ids, keys = {entry[0] for entry in known}, [key for _, key in place_names]
    for town_id, counts in neighbours.items():
        village, streets_there = counts.most_common(1)[0]
        if town_id == NO_PLACE or town_id in known_ids or village == NO_PLACE or streets_there * 2 < counts.total():
            continue
        place_names[town_id] = place_names[village][0], f"{keys[village]}|{keys[town_id]}"
        for offset in range(0, len(info), 20):
            if struct.unpack_from("<II", info, offset + 12) == (town_id, village):
                struct.pack_into("<I", info, offset + 16, NO_PLACE)
        # Zo staat de plaats zelf er in de zoekresultaten maar één keer.
        place_info[village][2] = max(place_info[village][2], place_info[town_id][2])
        place_info[town_id][2] = 0

    grid, grid_streets = bytearray(), bytearray()
    for key in sorted(cells):
        grid += struct.pack("<II", key, len(grid_streets) // 4)
        grid_streets += struct.pack(f"<{len(cells[key])}I", *sorted(cells[key]))
    grid += struct.pack("<II", 0xFFFFFFFF, len(grid_streets) // 4)

    sections = {
        "plaatsen": "".join(f"{name}\t{key}\n" for name, key in place_names).encode(),
        "plaatsinfo": b"".join(struct.pack("<iiI", *entry) for entry in place_info),
        "straatnamen": bytes(names),
        "straatinfo": bytes(info),
        "huizen": bytes(chunks),
        "huizenindex": struct.pack(f"<{len(offsets)}I", *offsets),
        "postcodes": b"".join(struct.pack("<II", *entry) for entry in sorted(postcodes)),
        "vakken": bytes(grid),
        "vakstraten": bytes(grid_streets),
    }
    header, position = {
        "versie": FORMAT_VERSION, "land": country.upper(), "datum": date, "bronnen": list(sources),
        "straten": count, "adressen": total, "stuk": CHUNK, "blokken": {},
    }, 0
    for name, data in sections.items():
        header["blokken"][name] = [position, len(data)]
        # De app leest getallen rechtstreeks, dus elk blok begint op een veelvoud van 4.
        position += len(data) + -len(data) % 4
    head = json.dumps(header, ensure_ascii=False).encode()
    head += b" " * (-len(head) % 4)
    with open(target, "wb") as output:
        output.write(MAGIC + struct.pack("<I", len(head)) + head)
        for data in sections.values():
            output.write(data + b"\0" * (-len(data) % 4))
    return header


def group_rows(rows):
    """Voegt gesorteerde rijen (plaats, straat, nummer, toevoeging, x, y, postcode) samen per straat."""
    current, houses = None, []
    for town, street, *entry in rows:
        if (town, street) != current:
            if houses:
                yield *current, houses
            current, houses = (town, street), []
        houses.append(tuple(entry))
    if houses:
        yield *current, houses


# MARK: Bronnen

# Fiets- en voetpaden zijn verboden voor brommobielen; een snelweg is geen bestemming.
ROAD_CLASSES = ["trunk", "primary", "secondary", "tertiary", "unclassified", "residential", "living_street", "service", "track"]
OVERTURE = "overturemaps-us-west-2/release"
# Hier mist Overture de adressen van een deel van het land.
OSM_AREAS = {"de": ["germany/bayern"]}
OSM_CREDIT = "© OpenStreetMap-bijdragers"
# De landen waarvan Overture een lijst met een open licentie heeft, met de naam die daarbij hoort.
# Van alle andere landen komen de adressen uit OpenStreetMap.
CREDITS = {
    "nl": "BAG, Kadaster", "be": "BOSA, BeST Address (CC BY 4.0)", "lu": "Administration du cadastre et de la topographie",
    "de": "Landesvermessungen der Bundesländer (dl-de/by-2-0, dl-de/zero-2-0, CC BY 4.0)",
    "fr": "Base Adresse Nationale (Licence Ouverte 2.0)", "at": "BEV, Adressregister (CC BY 4.0)",
    "pt": "INE, BGE (CC BY 4.0)", "es": "IGN, CartoCiudad (CC BY 4.0)", "it": "ISTAT, ANNCSU (CC BY 4.0)",
    "pl": "GUGiK, PRG",
}


def storage():
    import os
    import pyarrow.fs
    options = {"anonymous": True, "region": "us-west-2"}
    # Achter een proxy gebruikt pyarrow de instellingen uit de omgeving niet vanzelf.
    if proxy := os.environ.get("HTTPS_PROXY"):
        options["proxy_options"] = proxy
    if bundle := os.environ.get("SSL_CERT_FILE"):
        options["tls_ca_file_path"] = bundle
    return pyarrow.fs.S3FileSystem(**options)


def overture(theme, release):
    import pyarrow.dataset
    return pyarrow.dataset.dataset(f"{OVERTURE}/{release}/{theme}", filesystem=storage(), format="parquet")


def points(column):
    """Lengte en breedte uit een kolom met punten in WKB."""
    import numpy
    import shapely
    geometry = shapely.from_wkb(column.to_numpy(zero_copy_only=False))
    if (shapely.get_type_id(geometry) != 0).any():
        # Van een weg telt het midden.
        geometry = shapely.line_interpolate_point(geometry, 0.5, normalized=True)
    return numpy.rint(shapely.get_x(geometry) * SCALE).astype("int32"), numpy.rint(shapely.get_y(geometry) * SCALE).astype("int32")


def overture_addresses(country, release):
    """De adressen van een land als tabel met town, street, number, suffix, x, y en code."""
    import pyarrow
    import pyarrow.compute as pc
    source = overture("theme=addresses/type=address/", release)
    columns = ["street", "number", "unit", "postcode", "address_levels", "geometry"]
    tables = []
    for batch in source.to_batches(columns=columns, filter=pc.field("country") == country.upper()):
        if not batch.num_rows:
            continue
        x, y = points(batch["geometry"])
        towns = [levels[-1]["value"] or "" if levels else "" for levels in batch["address_levels"].to_pylist()]
        houses = [house(*pair) for pair in zip(batch["number"].to_pylist(), batch["unit"].to_pylist())]
        table = pyarrow.table({
            "town": towns, "street": batch["street"], "number": pyarrow.array([h and h[0] for h in houses], "int32"),
            "suffix": [h and h[1] for h in houses], "x": x, "y": y, "code": pc.fill_null(batch["postcode"], ""),
        })
        tables.append(table.filter(pc.and_(table["number"].is_valid(), table["street"].is_valid())))
    return tables


def osm_addresses(area, work):
    """Adressen uit OpenStreetMap, met dezelfde kolommen als overture_addresses."""
    import osmium
    import pyarrow
    from build import GEOFABRIK, fetch, run
    raw, small = work / "adressen-raw.osm.pbf", work / "adressen.osm.pbf"
    fetch(f"{GEOFABRIK}/{area}-latest.osm.pbf", raw)
    run("osmium", "tags-filter", "--no-progress", "--overwrite", "-o", small, raw, "nw/addr:housenumber")
    raw.unlink()
    return [pyarrow.Table.from_pylist(list(osm_rows(small, osmium)), schema=osm_schema(pyarrow))]


def osm_schema(pyarrow):
    text_type, number = pyarrow.string(), pyarrow.int32()
    return pyarrow.schema([("town", text_type), ("street", text_type), ("number", number), ("suffix", text_type),
                           ("x", number), ("y", number), ("code", text_type)])


def osm_rows(path, osmium):
    for item in osmium.FileProcessor(str(path)).with_locations():
        tags = item.tags
        street, number = tags.get("addr:street") or tags.get("addr:place"), tags.get("addr:housenumber")
        if not street or not number:
            continue
        if item.is_node():
            location = item.location
        elif item.is_way():
            location = next((node.location for node in item.nodes if node.location.valid()), None)
        else:
            continue
        if location is None or not location.valid():
            continue
        # Eén object kan meer nummers hebben, zoals 12;14.
        for part in re.split(r"[;,]", number):
            if parsed := house(part, None):
                yield {"town": tags.get("addr:city") or "", "street": street, "number": parsed[0], "suffix": parsed[1],
                       "x": round(location.lon * SCALE), "y": round(location.lat * SCALE), "code": tags.get("addr:postcode") or ""}


def villages(country, release):
    import pyarrow.compute as pc
    table = overture("theme=divisions/type=division/", release).to_table(
        columns=["names", "population", "geometry"],
        filter=(pc.field("country") == country.upper()) & (pc.field("subtype") == "locality"))
    x, y = points(table["geometry"].combine_chunks())
    names = [names["primary"] for names in table["names"].to_pylist()]
    result = zip(names, x.tolist(), y.tolist(), table["population"].to_pylist())
    # De grootste eerst: bij twee plaatsen met dezelfde naam dicht bij elkaar telt die.
    return sorted(result, key=by_size)


def by_size(village):
    return -(village[3] or 0), village[0]


def overture_roads(country, release):
    """Eén plek per wegnaam per vak van ongeveer een kilometer."""
    import pyarrow.compute as pc
    import shapely
    area = overture("theme=divisions/type=division_area/", release).to_table(columns=["geometry"], filter=(
        (pc.field("country") == country.upper()) & pc.field("subtype").isin(["country", "dependency"]) & (pc.field("class") == "land")))
    # Overzeese gebieden horen er niet bij.
    parts = [part for shape in shapely.from_wkb(area["geometry"].to_pylist()) for part in shapely.get_parts(shape)]
    border = shapely.union_all([part for part in parts if -32 < part.centroid.x < 45 and 27 < part.centroid.y < 72]).simplify(0.002)
    shapely.prepare(border)
    west, south, east, north = border.bounds
    source, found = overture("theme=transportation/type=segment/", release), {}
    for batch in source.to_batches(columns=["names", "class", "geometry"], filter=(
            (pc.field("bbox", "xmin") < east) & (pc.field("bbox", "xmax") > west) & (pc.field("bbox", "ymin") < north)
            & (pc.field("bbox", "ymax") > south) & pc.field("class").isin(ROAD_CLASSES) & pc.field("names", "primary").is_valid())):
        if not batch.num_rows:
            continue
        x, y = points(batch["geometry"])
        inside = shapely.contains_xy(border, x / SCALE, y / SCALE)
        for names, px, py, wanted in zip(batch["names"].to_pylist(), x.tolist(), y.tolist(), inside.tolist()):
            if wanted:
                found.setdefault((names["primary"], px // 1_000, py // 1_000), (px, py))
    return sorted((name, x, y) for (name, _, _), (x, y) in found.items())


def table_rows(table):
    """Gesorteerde rijen, in stukken naar Python zodat het geheugen klein blijft."""
    for batch in table.to_batches(max_chunksize=200_000):
        columns = [batch[name].to_pylist() for name in ("town", "street", "number", "suffix", "x", "y", "code")]
        yield from zip(*columns)


def country_codes(country):
    """Eén download kan meer landen dekken, zoals Guernsey en Jersey."""
    return sorted({code.lower() for download in country["downloads"] for code in download.get("codes", [country["country"]])})


def build(country, release, work, out):
    import numpy
    import pyarrow
    import shapely
    from build import border, fetch_borders
    from offline import entry
    code = country["country"]
    downloads, codes = country["downloads"], country_codes(country)
    is_open = code in CREDITS
    tables = overture_addresses(code, release) if is_open else []
    # De plaatsen en de wegen zonder adressen komen uit OpenStreetMap.
    credits = [CREDITS[code], OSM_CREDIT] if is_open else [OSM_CREDIT]
    for area in OSM_AREAS.get(code, ()) if is_open else sorted({area for d in downloads for area in d["areas"]}):
        tables += osm_addresses(area, work)
    table = pyarrow.concat_tables(table.cast(osm_schema(pyarrow)) for table in tables)
    # Namen eerst gelijk trekken, zodat een straat na het sorteren bij elkaar staat.
    for name in ("town", "street"):
        column = table[name].combine_chunks().dictionary_encode()
        tidied = pyarrow.array([tidy(value) for value in column.dictionary.to_pylist()], pyarrow.string())
        table = table.set_column(table.schema.get_field_index(name), name, tidied.take(column.indices))
    places = sorted((place for part in codes for place in villages(part, release)), key=by_size)
    roads = [road for part in codes for road in overture_roads(part, release)]
    # Bij Ierland hoort alleen het noorden van GB.
    needs_clipping = len(downloads) > 1 or len(codes) > 1
    if needs_clipping:
        fetch_borders([country], work)

    for download in downloads:
        part, near, named = table, places, roads
        if needs_clipping:
            area = border(download, work)
            shapely.prepare(area)
            inside = shapely.contains_xy(area, table["x"].to_numpy() / SCALE, table["y"].to_numpy() / SCALE)
            part = table.filter(pyarrow.array(inside))
            near = [v for v in places if shapely.contains_xy(area, v[1] / SCALE, v[2] / SCALE)]
            named = [r for r in roads if shapely.contains_xy(area, r[1] / SCALE, r[2] / SCALE)]
        part = part.sort_by([("town", "ascending"), ("street", "ascending")])
        target = out / f"{download['id']}.adressen"
        header = write_index(group_rows(table_rows(part)), near, code, target, credits, release, named)
        print(f"{download['id']}: {header['adressen']} adressen in {header['straten']} straten, "
              f"{target.stat().st_size / 1e6:.1f} MB", flush=True)
        # Een nieuwe versie van Overture krijgt een nieuwe naam; de app vergelijkt versies als getallen.
        entry(target, download["id"], "addresses", release.replace("-", "."), credits, out)


def latest_release():
    from pyarrow import fs
    folders = storage().get_file_info(fs.FileSelector(OVERTURE))
    return max(folder.base_name for folder in folders if re.fullmatch(r"\d{4}-\d\d-\d\d\.\d+", folder.base_name))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", help="landcodes, met komma's")
    parser.add_argument("--release", help="versie van Overture Maps, bijvoorbeeld 2026-12-16.0 (standaard de nieuwste)")
    parser.add_argument("--work", type=Path, default=HERE / "work")
    parser.add_argument("--out", type=Path, default=HERE / "dist")
    args = parser.parse_args()
    args.work.mkdir(parents=True, exist_ok=True)
    args.out.mkdir(parents=True, exist_ok=True)
    only = set(args.only.split(",")) if args.only else None
    countries = json.loads((HERE / "regions.json").read_text())
    for country in countries:
        if only is None or country["country"] in only:
            build(country, args.release or latest_release(), args.work, args.out)


if __name__ == "__main__":
    main()
