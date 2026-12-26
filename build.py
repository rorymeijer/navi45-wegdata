#!/usr/bin/env python3
"""Maakt de wegdata voor Navi45: één wegennet voor alle landen, verdeeld in een download per land.

Voorbeeld:
  python build.py --version 2027.01.02 --base-url https://github.com/rorymeijer/navi45-wegdata/releases/download/2027.01.02
"""
import argparse
import hashlib
import json
import shutil
import subprocess
import tarfile
from pathlib import Path

import shapely
import valhalla

import brommobiel

HERE = Path(__file__).resolve().parent
GEOFABRIK = "https://download.geofabrik.de/europe"
FORMAT_VERSION = 1
# Elk deel is een volledige tar. Kleine delen houden de tijdelijke ruimte op het toestel klein.
MAX_PART_BYTES = 500_000_000
CHUNK = 4 * 1024 * 1024
TILE_DEGREES = {0: 4.0, 1: 1.0, 2: 0.25}
# Alleen wat een route kan gebruiken. Fiets- en voetpaden zijn verboden voor brommobielen.
KEEP = [
    "w/highway=motorway,motorway_link,trunk,trunk_link,primary,primary_link,secondary,secondary_link,tertiary,tertiary_link",
    "w/highway=unclassified,residential,living_street,service,road,track",
    "w/route=ferry",
    "r/type=restriction,connectivity",
    "r/type=restriction:*",
    "r/admin_level=2,4",
]


def run(*command, stdout=None):
    print("+", *command, flush=True)
    subprocess.run([str(part) for part in command], check=True, stdout=stdout)


def fetch(url, target):
    run("curl", "-fsSL", "--retry", "30", "--retry-all-errors", "--retry-delay", "60", "-o", target, url)


def prepare_map(regions, work):
    """Downloadt elk land, houdt alleen de wegen over en voegt alles samen tot één kaart."""
    filtered = []
    for region in regions:
        raw, small = work / "raw.osm.pbf", work / f"{region['id']}.osm.pbf"
        fetch(f"{GEOFABRIK}/{region['source']}-latest.osm.pbf", raw)
        fetch(f"{GEOFABRIK}/{region['source']}.poly", work / f"{region['id']}.poly")
        run("osmium", "tags-filter", "--no-progress", "--overwrite", "-o", small, raw, *KEEP)
        print(f"{region['id']}: {raw.stat().st_size / 1e6:.0f} MB kaart, {small.stat().st_size / 1e6:.0f} MB wegen", flush=True)
        raw.unlink()
        filtered.append(small)
    # Op de grens overlappen de kaarten. Laat dan het land met eigen regels voorgaan, zodat een weg overal gelijk is.
    neighbours = {}
    for region, small in zip(regions, filtered):
        if region["id"] in brommobiel.MOPED_BAN_IS_SEPARATE:
            neighbours.update(dict.fromkeys(brommobiel.own_rules(small, region["id"]), region["id"]))
    adjusted = []
    for region, small in zip(regions, filtered):
        adjusted.append(work / f"{region['id']}-brommobiel.osm.pbf")
        changed = brommobiel.apply(small, adjusted[-1], region["id"], neighbours)
        small.unlink()
        print(f"{region['id']}: brommobielregels toegepast op {changed} wegen", flush=True)

    merged = work / "roads.osm.pbf"
    run("osmium", "merge", "--no-progress", "--overwrite", "-o", merged, *adjusted)
    for file in adjusted:
        file.unlink()
    return merged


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


def package(region, names, tiles, out, base_url):
    """Schrijft de tegels van een land als losse tars. Grenstegels zitten in elk land dat ze raakt, met gelijke inhoud."""
    paths, current, size = [], None, 0
    for name in names:
        length = (tiles / name).stat().st_size + 1024
        if current is None or size + length > MAX_PART_BYTES:
            if current:
                current.close()
            paths.append(out / f"{region['id']}.tar.{len(paths)}")
            # Bewust zonder index.bin: de app voegt landen samen en dan zou de index niet meer kloppen.
            current, size = tarfile.open(paths[-1], "w", format=tarfile.USTAR_FORMAT), 0
        info = tarfile.TarInfo(name)
        info.size = (tiles / name).stat().st_size
        with open(tiles / name, "rb") as source:
            current.addfile(info, source)
        size += length
    if current is None:
        raise SystemExit(f"Geen wegdata voor {region['id']}")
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
        "costing_options": {costing: {"exclude_highways": True, "exclude_tolls": True, "top_speed": 80, "fixed_speed": 45}},
        "units": "kilometers",
        "language": "nl-NL",
    })))["trip"]


def check_routes(region_tiles, config, tiles, work):
    """Test elke rit met precies de landen die een gebruiker ervoor downloadt."""
    routes = json.loads((HERE / "routes.json").read_text())
    problems = []
    for route in routes["possible"] + routes["detour"]:
        if not set(route["regions"]) <= set(region_tiles):
            continue
        folder = work / "check"
        shutil.rmtree(folder, ignore_errors=True)
        for name in set().union(*(region_tiles[region] for region in route["regions"])):
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).hardlink_to(tiles / name)
        settings = json.loads(config.read_text())
        settings["mjolnir"]["tile_dir"] = str(folder)
        settings["mjolnir"].pop("tile_extract", None)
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
            good = min(lengths, default=route["minKilometers"]) >= route["minKilometers"]
        else:
            good = min(lengths, default=float("inf")) <= route["maxKilometers"]
        line = f"{route['name']}: {', '.join(answers)}"
        print(f"{'goed' if good else 'FOUT'}: {line}", flush=True)
        if not good:
            problems.append(line)
    return problems


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", required=True, help="versie van de wegdata, bijvoorbeeld 2027.01.02")
    parser.add_argument("--base-url", required=True, help="adres waar de bestanden online komen te staan")
    parser.add_argument("--only", help="alleen deze landen, bijvoorbeeld nl,be,lu")
    parser.add_argument("--work", type=Path, default=Path("work"))
    parser.add_argument("--out", type=Path, default=Path("dist"))
    args = parser.parse_args()

    regions = json.loads((HERE / "regions.json").read_text())
    if args.only:
        regions = [region for region in regions if region["id"] in args.only.split(",")]
    work, out = args.work.resolve(), args.out.resolve()
    for folder in (work, out):
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)

    config, tiles = build_tiles(prepare_map(regions, work), work)
    boxes = {str(path.relative_to(tiles)): tile_box(str(path.relative_to(tiles))) for path in sorted(tiles.rglob("*.gph"))}
    region_tiles = {}
    for region in regions:
        border = read_poly(work / f"{region['id']}.poly")
        shapely.prepare(border)
        region_tiles[region["id"]] = [name for name, box in boxes.items() if shapely.intersects(border, box)]

    problems = check_routes(region_tiles, config, tiles, work)
    catalog = {"formatVersion": FORMAT_VERSION, "regions": []}
    for region in regions:
        parts = package(region, region_tiles[region["id"]], tiles, out, args.base_url.rstrip("/"))
        catalog["regions"].append({
            "id": region["id"],
            "name": region["name"],
            "countryCodes": region["countryCodes"],
            "version": args.version,
            "parts": parts,
        })
        print(f"{region['id']}: {sum(part['bytes'] for part in parts) / 1e6:.0f} MB in {len(parts)} delen", flush=True)
    (out / "catalog.json").write_text(json.dumps(catalog, indent=2, ensure_ascii=False))
    if problems:
        raise SystemExit("Niet publiceren, deze ritten kloppen niet:\n" + "\n".join(problems))


if __name__ == "__main__":
    main()
