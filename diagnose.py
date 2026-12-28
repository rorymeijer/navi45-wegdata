import json, re
from pathlib import Path
import osmium, valhalla
import brommobiel, build
work = Path("work").resolve(); work.mkdir()
src = Path("kaarten/no.osm.pbf")
print("wegen Malvik/Stjørdal", flush=True)
for w in brommobiel.ways(src).with_locations():
    t = {x.k: x.v for x in w.tags}
    if t.get("highway") not in ("trunk", "trunk_link", "primary", "secondary", "tertiary", "unclassified"): continue
    ns = [n for n in w.nodes if n.location.valid()]
    if not ns or not (63.38 < ns[0].lat < 63.49 and 10.42 < ns[0].lon < 10.95): continue
    odd = brommobiel.is_forbidden(t, "no") or any(k in t for k in ("toll", "access", "motor_vehicle", "motorcar", "construction", "vehicle", "moped"))
    if odd or t.get("ref") in ("950", "Fv950"):
        keep = {k: v for k, v in t.items() if not k.startswith(("name", "source", "lane", "turn"))}
        print(w.id, "DICHT" if brommobiel.is_forbidden(t, "no") else "open", f"{ns[0].lat:.4f},{ns[0].lon:.4f} > {ns[-1].lat:.4f},{ns[-1].lon:.4f}", keep, flush=True)
brommobiel.apply(src, work / "no.osm.pbf", "no")
config, tiles = build.build_tiles(work / "no.osm.pbf", work)
c = json.loads(config.read_text()); c["mjolnir"].pop("tile_extract", None)
c["service_limits"]["max_distance_disable_hierarchy_culling"] = 300_000
config.write_text(json.dumps(c))
actor = valhalla.Actor(str(config))
P = {"Trondheim": (63.4305, 10.3951), "Ranheim": (63.4275, 10.5400), "Vikhammer": (63.4400, 10.6300), "Hommelvik": (63.4110, 10.7950), "Hell": (63.4450, 10.8980), "Stjørdal": (63.4692, 10.9172)}
def go(a, b, **o):
    for cost in ("auto", "motor_scooter"):
        q = {"locations": [{"lat": x[0], "lon": x[1], "search_cutoff": 2000} for x in (P[a], P[b])], "costing": cost, "units": "kilometers",
             "costing_options": {cost: {"exclude_highways": True, "exclude_tolls": True, "top_speed": 80, "fixed_speed": 45, "disable_hierarchy_pruning": True, **o}}}
        try:
            t = json.loads(actor.route(json.dumps(q)))["trip"]
            print(a, b, o, cost, round(t["summary"]["length"], 1), "SNELWEG" if t["summary"]["has_highway"] else "", [(m.get("street_names", ["-"])[0], round(m["length"], 1)) for m in t["legs"][0]["maneuvers"] if m["length"] > 1], flush=True)
        except Exception as e: print(a, b, o, cost, e, flush=True)
n = list(P)
for a, b in zip(n, n[1:]): go(a, b); go(b, a)
go("Trondheim", "Stjørdal"); go("Trondheim", "Stjørdal", exclude_tolls=False); go("Stjørdal", "Trondheim")
