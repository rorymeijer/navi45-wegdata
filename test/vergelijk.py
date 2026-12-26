"""Vergelijkt routes van de app tussen wegdata met en zonder fiets- en voetpaden."""
import json
import sys
from collections import Counter

import valhalla

BASE = dict(exclude_highways=True, exclude_tolls=True, use_tolls=0.0, use_ferry=.2, top_speed=80, fixed_speed=45,
            speed_penalty_factor=.55, disable_hierarchy_pruning=True)
COSTING = {"auto": dict(BASE, use_highways=0.0, use_distance=.35),
           "motor_scooter": dict(BASE, exclude_tunnels=False, use_primary=.08, use_hills=.5, use_tracks=.1)}
PLACES = {"Amsterdam": (52.3676, 4.9041), "Utrecht": (52.0907, 5.1214), "Almere": (52.3490, 5.1458),
          "DenHaag": (52.0806, 4.3101), "Breda": (51.5865, 4.7760), "Tilburg": (51.5606, 5.0919),
          "Groningen": (53.2194, 6.5665), "Assen": (52.9928, 6.5642), "Middelburg": (51.4988, 3.6109),
          "Terneuzen": (51.3350, 3.8280), "Zwolle": (52.5168, 6.0830), "Deventer": (52.2550, 6.1639),
          "Maastricht": (50.8514, 5.6910), "Heerlen": (50.8882, 5.9795), "Leiden": (52.1601, 4.4970)}
TRIPS = [("Amsterdam", "Utrecht"), ("Almere", "DenHaag"), ("Breda", "Tilburg"), ("Groningen", "Assen"),
         ("Middelburg", "Terneuzen"), ("Zwolle", "Deventer"), ("Maastricht", "Heerlen"), ("Leiden", "DenHaag"),
         ("Groningen", "Maastricht")]
actor = valhalla.Actor(sys.argv[1])
for start, end in TRIPS:
    for name, options in COSTING.items():
        request = {"locations": [{"lat": lat, "lon": lon} for lat, lon in (PLACES[start], PLACES[end])],
                   "costing": name, "costing_options": {name: options}, "units": "kilometers"}
        try:
            trip = json.loads(actor.route(json.dumps(request)))["trip"]
        except Exception as error:
            print(f"UIT {start}-{end:12}{name:14} FOUT {str(error)[:60]}")
            continue
        found = Counter()
        for leg in trip["legs"]:
            answer = json.loads(actor.trace_attributes(json.dumps({
                "encoded_polyline": leg["shape"], "costing": name, "shape_match": "map_snap",
                "filters": {"action": "include", "attributes": ["edge.road_class", "edge.length", "edge.use", "edge.speed_limit"]}})))
            for edge in answer["edges"]:
                if edge.get("road_class") in ("motorway", "trunk"):
                    found[edge["road_class"]] += edge["length"]
                if edge.get("use") in ("cycleway", "path", "footway", "ferry"):
                    found[edge["use"]] += edge["length"]
                if isinstance(edge.get("speed_limit"), int) and edge["speed_limit"] > 80:
                    found["boven80"] += edge["length"]
        print(f"UIT {start}-{end:12}{name:14}{trip['summary']['length']:7.1f} km ", {k: round(v, 1) for k, v in found.items()})
