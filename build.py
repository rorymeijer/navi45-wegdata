#!/usr/bin/env python3
"""Maakt de wegdata voor Navi45: per gebied een Valhalla-tar, plus catalog.json voor de app.

Voorbeeld:
  python build.py --version 2027.01.02 --base-url https://github.com/rorymeijer/navi45-wegdata/releases/download/2027.01.02
"""
import argparse
import hashlib
import json
import shutil
import subprocess
import urllib.request
from pathlib import Path

import valhalla

import brommobiel

HERE = Path(__file__).resolve().parent
FORMAT_VERSION = 1
# GitHub weigert release-bestanden vanaf 2 GiB.
MAX_PART_BYTES = 1_900_000_000
CHUNK = 4 * 1024 * 1024


def run(*command, stdout=None):
    print("+", *command, flush=True)
    subprocess.run([str(part) for part in command], check=True, stdout=stdout)


def fetch(source, target):
    if source.startswith("https://"):
        with urllib.request.urlopen(source) as response, open(target, "wb") as output:
            shutil.copyfileobj(response, output, CHUNK)
    else:
        shutil.copyfile(source, target)


def build_tiles(region, work):
    pbf, config, tar = work / "source.osm.pbf", work / "valhalla.json", work / "tiles.tar"
    fetch(region["source"], pbf)
    if "NL" in region["countryCodes"]:
        adjusted = work / "brommobiel.osm.pbf"
        print(f"Brommobielregels: {brommobiel.apply(pbf, adjusted)} wegen aangepast", flush=True)
        adjusted.replace(pbf)
    with open(config, "w") as output:
        # Losse fiets- en voetpaden zijn verboden voor brommobielen en maken de download bijna twee keer zo groot.
        run("valhalla_build_config",
            "--mjolnir-tile-dir", work / "tiles",
            "--mjolnir-tile-extract", tar,
            "--mjolnir-admin", work / "admins.sqlite",
            "--mjolnir-include-bicycle", "False",
            "--mjolnir-include-pedestrian", "False",
            stdout=output)
    run("valhalla_build_admins", "-c", config, pbf)
    run("valhalla_build_tiles", "-c", config, pbf)
    pbf.unlink()
    run("valhalla_build_extract", "-c", config, "--overwrite")
    shutil.rmtree(work / "tiles")
    return config, tar


def find_route(actor, costing, points):
    return json.loads(actor.route(json.dumps({
        "locations": [{"lat": lat, "lon": lon, "search_cutoff": 2000} for lat, lon in points],
        "costing": costing,
        "costing_options": {costing: {"exclude_highways": True, "top_speed": 80, "fixed_speed": 45}},
        "units": "kilometers",
        "language": "nl-NL",
    })))["trip"]


def check_routes(region, config):
    """Publiceer nooit wegdata waarmee de app geen route, of een verboden route, zou geven."""
    actor = valhalla.Actor(str(config))
    for costing in ("auto", "motor_scooter"):
        summary = find_route(actor, costing, region["testRoute"])["summary"]
        if summary["length"] <= 0 or summary["has_highway"]:
            raise SystemExit(f"Testroute voor {region['id']} ({costing}) is niet bruikbaar: {summary}")
        print(f"Testroute {region['id']} ({costing}): {summary['length']} km")
        for points in region.get("forbiddenRoutes", []):
            try:
                summary = find_route(actor, costing, points)["summary"]
            except valhalla.ValhallaError as error:
                if "No path" not in str(error):
                    raise
                print(f"Geen route bij {points} ({costing}), zoals het hoort")
            else:
                raise SystemExit(f"Verboden route bij {points} ({costing}): {summary}")


def split(tar, region, out, base_url):
    parts = []
    with open(tar, "rb") as source:
        while True:
            name = f"{region['id']}.tar.{len(parts)}"
            digest, size = hashlib.sha256(), 0
            with open(out / name, "wb") as target:
                while size < MAX_PART_BYTES:
                    chunk = source.read(min(CHUNK, MAX_PART_BYTES - size))
                    if not chunk:
                        break
                    target.write(chunk)
                    digest.update(chunk)
                    size += len(chunk)
            if size == 0:
                (out / name).unlink()
                return parts
            parts.append({"url": f"{base_url}/{name}", "bytes": size, "sha256": digest.hexdigest()})


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", required=True, help="versie van de wegdata, bijvoorbeeld 2027.01.02")
    parser.add_argument("--base-url", required=True, help="adres waar de bestanden online komen te staan")
    parser.add_argument("--regions", type=Path, default=HERE / "regions.json")
    parser.add_argument("--work", type=Path, default=Path("work"))
    parser.add_argument("--out", type=Path, default=Path("dist"))
    args = parser.parse_args()

    args.out.mkdir(parents=True, exist_ok=True)
    catalog = {"formatVersion": FORMAT_VERSION, "regions": []}
    for region in json.loads(args.regions.read_text()):
        work = args.work / region["id"]
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        config, tar = build_tiles(region, work.resolve())
        check_routes(region, config)
        catalog["regions"].append({
            "id": region["id"],
            "name": region["name"],
            "countryCodes": region["countryCodes"],
            "version": args.version,
            "parts": split(tar, region, args.out, args.base_url.rstrip("/")),
        })
        shutil.rmtree(work)
    (args.out / "catalog.json").write_text(json.dumps(catalog, indent=2, ensure_ascii=False))
    for file in sorted(args.out.iterdir()):
        print(f"{file.name}: {file.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
