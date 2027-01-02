#!/usr/bin/env python3
"""Maakt de wegdata voor Navi45: één wegennet voor alle landen, verdeeld in downloads per land of landsdeel.

Voorbeeld:
  python build.py --version 2027.01.02 --base-url https://github.com/rorymeijer/navi45-wegdata/releases/download/2027.01.02
"""
import argparse
import hashlib
import json
import shutil
import subprocess
import tarfile
import time
from pathlib import Path

import shapely
import valhalla

import brommobiel
import c9
import landen

HERE = Path(__file__).resolve().parent
GEOFABRIK = "https://download.geofabrik.de"
FORMAT_VERSION = 1
# Elk deel is een volledige tar. Kleine delen houden de tijdelijke ruimte op het toestel klein.
MAX_PART_BYTES = 500_000_000
CHUNK = 4 * 1024 * 1024
TILE_DEGREES = {0: 4.0, 1: 1.0, 2: 0.25}


def run(*command, stdout=None):
    print(time.strftime("%H:%M:%S"), "+", *command, flush=True)
    subprocess.run([str(part) for part in command], check=True, stdout=stdout)


def fetch(url, target):
    # Zonder snelheidsgrens blijft een vastgelopen download eindeloos hangen.
    run("curl", "-fsSL", "--connect-timeout", "30", "--speed-limit", "10000", "--speed-time", "60", "--retry", "5", "--retry-all-errors", "--retry-delay", "60", "-o", target, url)


def geofabrik(country, path):
    return f"{GEOFABRIK}/{country.get('continent', 'europe')}/{path}"


def fetch_roads(country, work, cache):
    """Geeft de wegen van een land. Een eerder bewaarde kaart hoeft niet opnieuw bij Geofabrik te worden gehaald."""
    code = country["country"]
    roads = cache / f"{code}.osm.pbf"
    if roads.exists():
        print(f"{code}: bewaarde kaart gebruikt", flush=True)
        return roads
    raw, small = work / "raw.osm.pbf", work / "small.osm.pbf"
    fetch(geofabrik(country, f"{country['source']}-latest.osm.pbf"), raw)
    run("osmium", "tags-filter", "--no-progress", "--overwrite", "-o", small, "--expressions", HERE / "wegen.txt", raw)
    print(f"{code}: {raw.stat().st_size / 1e6:.0f} MB kaart, {small.stat().st_size / 1e6:.0f} MB wegen", flush=True)
    raw.unlink()
    # Pas verplaatsen als het bestand compleet is, zodat er nooit een half bestand wordt bewaard.
    shutil.move(small, roads)
    return roads


def prepare_map(countries, work, cache):
    """Downloadt elk land, houdt alleen de wegen over en voegt alles samen tot één kaart."""
    filtered = {country["country"]: fetch_roads(country, work, cache) for country in countries}

    closed = c9.closed_ways(filtered["nl"]) if "nl" in filtered else set()
    # Op de grens overlappen de kaarten. Laat dan het land met eigen regels voorgaan, zodat een weg overal gelijk is.
    neighbours = {}
    for code, small in filtered.items():
        if code in brommobiel.OWN_RULES:
            neighbours.update(dict.fromkeys(brommobiel.own_rules(small, code, closed if code == "nl" else ()), code))
    adjusted = []
    for code, small in filtered.items():
        adjusted.append(work / f"{code}-brommobiel.osm.pbf")
        changed = brommobiel.apply(small, adjusted[-1], code, neighbours, closed)
        print(f"{code}: brommobielregels toegepast op {changed} wegen", flush=True)

    merged = work / "roads.osm.pbf"
    run("osmium", "merge", "--no-progress", "--overwrite", "-o", merged, *adjusted)
    for file in adjusted:
        file.unlink()


def build_tiles(pbf, work):
    config, tiles = work / "valhalla.json", work / "tiles"
    with open(config, "w") as output:
        run("valhalla_build_config",
            "--mjolnir-tile-dir", tiles,
            "--mjolnir-tile-extract", "",
            "--mjolnir-admin", work / "admins.sqlite",
            "--mjolnir-include-bicycle", "False",
            "--mjolnir-include-pedestrian", "False",
            stdout=output)
    run("valhalla_build_admins", "-c", config, pbf)
    run("valhalla_build_tiles", "-c", config, pbf)
    pbf.unlink()
    return config, tiles


def poly_path(area, work):
    return work / f"{area.replace('/', '-')}.poly"


def fetch_borders(countries, work):
    for country in countries:
        for download in country["downloads"]:
            for area in download["areas"]:
                fetch(geofabrik(country, f"{area}.poly"), poly_path(area, work))


def border(download, work):
    """De grens van een download, samengesteld uit een of meer gebieden van Geofabrik."""
    return shapely.union_all([read_poly(poly_path(area, work)) for area in download["areas"]])


def read_poly(path):
    """Leest een Geofabrik-grens (https://wiki.openstreetmap.org/wiki/Osmosis/Polygon_Filter_File_Format)."""
    outer, holes, ring, hole = [], [], None, False
    for line in path.read_text().splitlines()[1:]:
        words = line.split()
        if ring is None:
            if words and words[0] != "END":
                ring, hole = [], words[0].startswith("!")
        elif words == ["END"]:
            (holes if hole else outer).append(shapely.make_valid(shapely.Polygon(ring)))
            ring = None
        elif words:
            ring.append((float(words[0]), float(words[1])))
    return shapely.difference(shapely.union_all(outer), shapely.union_all(holes))


def tile_box(name):
    level, *digits = name.removesuffix(".gph").split("/")
    size = TILE_DEGREES[int(level)]
    row, column = divmod(int("".join(digits)), int(360 / size))
    west, south = -180 + column * size, -90 + row * size
    return shapely.box(west, south, west + size, south + size)


def package(download, names, tiles, out, base_url):
    """Schrijft de tegels van een land als losse tars. Grenstegels zitten in elk land dat ze raakt, met gelijke inhoud."""
    paths, current, size = [], None, 0
    for name in names:
        length = (tiles / name).stat().st_size + 1024
        if current is None or size + length > MAX_PART_BYTES:
            if current:
                current.close()
            paths.append(out / f"{download['id']}.tar.{len(paths)}")
            # Bewust zonder index.bin: de app voegt landen samen en dan zou de index niet meer kloppen.
            current, size = tarfile.open(paths[-1], "w", format=tarfile.USTAR_FORMAT), 0
        info = tarfile.TarInfo(name)
        info.size = (tiles / name).stat().st_size
        with open(tiles / name, "rb") as source:
            current.addfile(info, source)
        size += length
    if current is None:
        raise SystemExit(f"Geen wegdata voor {download['id']}")
    current.close()
    return [{"url": f"{base_url}/{path.name}", "bytes": path.stat().st_size, "sha256": sha256(path)} for path in paths]


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        while chunk := source.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def find_route(actor, costing, points):
    return json.loads(actor.route(json.dumps({
        "locations": [{"lat": lat, "lon": lon, "search_cutoff": 2000} for lat, lon in points],
        "costing": costing,
        "costing_options": {costing: {"exclude_highways": True, "exclude_tolls": True, "top_speed": 80, "fixed_speed": 45,
                                        "disable_hierarchy_pruning": True}},
        "units": "kilometers",
        "language": "nl-NL",
    })))["trip"]


def check_routes(country_tiles, config, tiles, work, trials=()):
    """Test elke rit met precies de landen die een gebruiker ervoor downloadt."""
    routes = json.loads((HERE / "routes.json").read_text())
    # Ritten in een proefgebied laten alleen zien wat er kan; ze keuren de rest niet af.
    trial_routes = [{**route, "countries": [area["country"]], "trial": True} for area in trials for route in area["routes"]]
    problems = []
    for route in routes["possible"] + routes["detour"] + trial_routes:
        if not set(route["countries"]) <= set(country_tiles):
            continue
        folder = work / "check"
        shutil.rmtree(folder, ignore_errors=True)
        for name in set().union(*(country_tiles[code] for code in route["countries"])):
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).hardlink_to(tiles / name)
        settings = json.loads(config.read_text())
        settings["mjolnir"]["tile_dir"] = str(folder)
        settings["mjolnir"].pop("tile_extract", None)
        # Zelfde grens als in de app. Zonder deze instelling slaat Valhalla kleine wegen over en rijdt een brommobiel ver om.
        settings["service_limits"]["max_distance_disable_hierarchy_culling"] = 300_000
        check_config = work / "check.json"
        check_config.write_text(json.dumps(settings))
        actor = valhalla.Actor(str(check_config))

        lengths, answers = [], []
        for costing in ("auto", "motor_scooter"):
            try:
                summary = find_route(actor, costing, route["points"])["summary"]
                answers.append(f"{costing} {summary['length']:.1f} km" + (" SNELWEG" if summary["has_highway"] else ""))
                if not summary["has_highway"]:
                    lengths.append(summary["length"])
            except Exception as error:  # pyvalhalla heeft per versie een andere foutklasse
                answers.append(f"{costing}: {error}")
        # De app vraagt beide op en kiest de beste. Een te korte route betekent dat er een verboden weg in zit.
        if "minKilometers" in route:
            good = route["minKilometers"] <= min(lengths, default=route["minKilometers"]) <= route["maxKilometers"]
        else:
            good = min(lengths, default=float("inf")) <= route["maxKilometers"]
        line = f"{route['name']}: {', '.join(answers)}"
        print(f"{'goed' if good else 'lukt niet' if route.get('trial') else 'FOUT'}: {line}", flush=True)
        if not good and not route.get("trial"):
            problems.append(line)
    return problems


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", required=True, help="versie van de wegdata, bijvoorbeeld 2027.01.02")
    parser.add_argument("--base-url", required=True, help="adres waar de bestanden online komen te staan")
    parser.add_argument("--only", help="alleen deze landen, bijvoorbeeld nl,be,lu")
    parser.add_argument("--step", choices=["roads", "map", "network"],
                        help="alleen de wegen ophalen, de kaart voorbereiden, of daarmee verdergaan")
    parser.add_argument("--work", type=Path, default=Path("work"))
    parser.add_argument("--cache", type=Path, default=Path("kaarten"), help="map met opgehaalde kaarten; leegmaken om te verversen")
    parser.add_argument("--out", type=Path, default=Path("dist"))
    args = parser.parse_args()

    countries = landen.load(args.only)
    work, out = args.work.resolve(), args.out.resolve()
    if args.step != "network":
        for folder in (work, out):
            shutil.rmtree(folder, ignore_errors=True)
            folder.mkdir(parents=True)
        args.cache.mkdir(parents=True, exist_ok=True)
        if args.step == "roads":
            for country in countries:
                fetch_roads(country, work, args.cache.resolve())
            return
        fetch_borders(countries, work)
        prepare_map(countries, work, args.cache.resolve())
        if args.step == "map":
            return

    borders = {download["id"]: border(download, work) for country in countries for download in country["downloads"]}
    config, tiles = build_tiles(work / "roads.osm.pbf", work)
    boxes = {str(path.relative_to(tiles)): tile_box(str(path.relative_to(tiles))) for path in sorted(tiles.rglob("*.gph"))}
    download_tiles = {}
    for name, area in borders.items():
        shapely.prepare(area)
        download_tiles[name] = [tile for tile, box in boxes.items() if shapely.intersects(area, box)]

    country_tiles = {
        country["country"]: set().union(*(download_tiles[download["id"]] for download in country["downloads"]))
        for country in countries
    }
    problems = check_routes(country_tiles, config, tiles, work, [country for country in countries if country.get("trial")])
    catalog = {"formatVersion": FORMAT_VERSION, "regions": []}
    for country in countries:
        for download in country["downloads"]:
            parts = package(download, download_tiles[download["id"]], tiles, out, args.base_url.rstrip("/"))
            names = download.get("names")
            catalog["regions"].append({
                "id": download["id"],
                "name": names["nl"] if names else country["name"],
                **({"names": names} if names else {}),
                # Een download kan meer landen dekken, zoals Ierland met Noord-Ierland.
                "countryCodes": download.get("codes", [country["country"].upper()]),
                "version": args.version,
                "parts": parts,
            })
            print(f"{download['id']}: {sum(part['bytes'] for part in parts) / 1e6:.0f} MB in {len(parts)} delen", flush=True)
    (out / "catalog.json").write_text(json.dumps(catalog, indent=2, ensure_ascii=False))
    if problems:
        raise SystemExit("Niet publiceren, deze ritten kloppen niet:\n" + "\n".join(problems))


if __name__ == "__main__":
    main()
