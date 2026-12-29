#!/usr/bin/env python3
"""Maakt de kaart van één download (zie regions.json) als PMTiles, met Planetiler. Kaart.java bepaalt wat erin staat.

Voorbeeld:
  python kaart.py nl --planetiler planetiler.jar --zee water-polygons-split-3857.zip
"""
import argparse
import datetime
import json
import traceback
from pathlib import Path

import shapely

import tankstations
from build import GEOFABRIK, HERE, border, fetch, poly_path, run
from offline import entry

# Iets ruimer dan de grens, zodat de kaart van een buurland er zonder kier op aansluit.
MARGIN_DEGREES = 0.03


def find(name):
    for country in json.loads((HERE / "regions.json").read_text()):
        for download in country["downloads"]:
            if download["id"] == name:
                return country, download
    raise SystemExit(f"{name} staat niet in regions.json")


def write_poly(area, target):
    """Schrijft de buitenranden in het formaat van Osmosis, want dat leest Planetiler."""
    lines = ["kaart"]
    for index, part in enumerate(shapely.get_parts(area)):
        lines += [str(index + 1), *(f"  {x:.5f} {y:.5f}" for x, y in part.exterior.coords), "END"]
    target.write_text("\n".join([*lines, "END", ""]))


def fetch_map(download, work):
    files = []
    for area in download["areas"]:
        fetch(f"{GEOFABRIK}/{area}.poly", poly_path(area, work))
        files.append(work / f"{area.replace('/', '-')}.osm.pbf")
        fetch(f"{GEOFABRIK}/{area}-latest.osm.pbf", files[-1])
    if len(files) == 1:
        return files[0]
    merged = work / f"{download['id']}.osm.pbf"
    run("osmium", "merge", "--no-progress", "--overwrite", "-o", merged, *files)
    for file in files:
        file.unlink()
    return merged


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("id")
    parser.add_argument("--version", default=datetime.date.today().strftime("%Y.%m.%d"))
    parser.add_argument("--planetiler", required=True, help="planetiler.jar")
    parser.add_argument("--zee", default="", help="water-polygons-split-3857.zip van osmdata.openstreetmap.de")
    parser.add_argument("--memory", default="10g")
    parser.add_argument("--work", type=Path, default=HERE / "work")
    parser.add_argument("--out", type=Path, default=HERE / "dist")
    args = parser.parse_args()
    args.work.mkdir(parents=True, exist_ok=True)
    args.out.mkdir(parents=True, exist_ok=True)

    country, download = find(args.id)
    source = fetch_map(download, args.work)
    try:
        tankstations.make(source, args.id, country["country"], args.version, args.out, args.work)
    except Exception:
        # De kaart is belangrijker; de vorige lijst met tankstations blijft staan.
        traceback.print_exc()
    area = args.work / f"{args.id}-kaart.poly"
    outline = border(download, args.work)
    write_poly(outline.buffer(MARGIN_DEGREES).simplify(0.005), area)
    target = args.work / f"{args.id}.kaart"
    pmtiles = target.with_suffix(".pmtiles")
    run("java", f"-Xmx{args.memory}", "-cp", args.planetiler, HERE / "Kaart.java", f"--osm={source}", f"--zee={args.zee}",
        f"--polygon={area}", f"--output={pmtiles}", f"--tmpdir={args.work / 'planetiler'}")
    source.unlink()
    pmtiles.rename(target)
    print(f"{args.id}: kaart van {target.stat().st_size / 1e6:.0f} MB", flush=True)
    entry(target, args.id, "map", args.version, ["© OpenStreetMap-bijdragers"], args.out, bounds=outline.bounds)


if __name__ == "__main__":
    main()
