#!/usr/bin/env python3
"""Lijst van alle bestanden waarmee Navi45 zonder internet werkt, naast de wegdata: kaart, adressen en tankstations.

De bestanden staan in de vaste release `offline`. De versie zit in de naam, dus een nieuw bestand vervangt nooit een oud
bestand terwijl iemand het downloadt. Pas als alles er staat, wordt de lijst offline.json vervangen.

  python offline.py lijst --base-url URL --vorige oud.json --uit offline.json   # nieuwe lijst; wat ontbreekt blijft zoals het was
  python offline.py oud --vorige oud.json --nieuw offline.json --namen namen    # bestanden die weg mogen
"""
import argparse
import hashlib
import json
from pathlib import Path

FORMAT_VERSION = 1
# Een bestand op GitHub mag geen 2 GB zijn. In één deel kan de app een kaart ook van internet lezen, als hij nog niet binnen is.
MAX_PART_BYTES = 1_900_000_000
CHUNK = 4 * 1024 * 1024
# Een soort die een oudere app niet kent, slaat die app over.
EXTENSIONS = {"map": "kaart", "addresses": "adressen", "fuel": "tanken"}


def entry(source, region, kind, version, credits, out, limit=MAX_PART_BYTES, bounds=None):
    """Knipt een bestand in delen en zet er een beschrijving naast. De app plakt de delen achter elkaar."""
    parts = []
    with source.open("rb") as data:
        while True:
            target = out / f"{region}-{version}.{EXTENSIONS[kind]}.{len(parts)}"
            size, digest = 0, hashlib.sha256()
            with target.open("wb") as output:
                while size < limit and (chunk := data.read(min(CHUNK, limit - size))):
                    output.write(chunk)
                    digest.update(chunk)
                    size += len(chunk)
            if not size:
                target.unlink()
                break
            parts.append({"name": target.name, "bytes": size, "sha256": digest.hexdigest()})
    source.unlink()
    result = {"region": region, "kind": kind, "version": version, "parts": parts, "credits": credits}
    if bounds:
        result["bounds"] = [round(value, 4) for value in bounds]
    (out / f"{region}.{kind}.json").write_text(json.dumps(result, ensure_ascii=False))
    return result


def catalog(entries, previous, base_url):
    """Voegt nieuwe bestanden toe aan de vorige lijst."""
    files = {(file["region"], file["kind"]): file for file in (previous or {}).get("files", [])}
    for new in entries:
        parts = [{"url": f"{base_url}/{part['name']}", "bytes": part["bytes"], "sha256": part["sha256"]} for part in new["parts"]]
        files[new["region"], new["kind"]] = {**new, "parts": parts}
    return {"formatVersion": FORMAT_VERSION, "files": [files[key] for key in sorted(files)]}


def names(listing):
    return {part["url"].rsplit("/", 1)[1] for file in (listing or {}).get("files", []) for part in file["parts"]}


def outdated(present, previous, current):
    """De vorige versie blijft nog een ronde staan, want er kan een download lopen."""
    return sorted(set(present) - names(previous) - names(current) - {"offline.json"})


def read(path):
    return json.loads(path.read_text()) if path and path.exists() else None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("stap", choices=["lijst", "oud"])
    parser.add_argument("--dist", type=Path, default=Path("dist"))
    parser.add_argument("--base-url")
    parser.add_argument("--vorige", type=Path)
    parser.add_argument("--nieuw", type=Path)
    parser.add_argument("--namen", type=Path)
    parser.add_argument("--uit", type=Path)
    args = parser.parse_args()
    if args.stap == "lijst":
        entries = [json.loads(path.read_text()) for path in sorted(args.dist.glob("*.*.json"))]
        args.uit.write_text(json.dumps(catalog(entries, read(args.vorige), args.base_url), ensure_ascii=False, indent=1))
    else:
        print("\n".join(outdated(args.namen.read_text().split(), read(args.vorige), read(args.nieuw))))


if __name__ == "__main__":
    main()
