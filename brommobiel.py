"""Vertaalt de Nederlandse regels voor brommobielen naar toegang die Valhalla begrijpt.

Valhalla kent geen brommobiel. Navi45 vraagt routes op als auto en als bromfiets, en geen van beide klopt:
- een auto mag op een autoweg en voorbij bord C9, een brommobiel niet;
- een bromfiets moet vaak naar het fietspad, terwijl een brommobiel op de rijbaan moet blijven.

Bronnen:
- https://www.rijksoverheid.nl/themas/verkeer-en-vervoer/voertuigen-op-de-weg/bromfiets/brommobiel
- https://www.anwb.nl/juridisch-advies/in-het-verkeer/verkeersregels/bijzondere-regels-voor-brommobiel-en-canta
"""
import re

import osmium

ALLOWED = {"yes", "designated", "permissive"}
FORBIDDEN = {"no", "private", "restricted", "agricultural", "forestry"}
PATHS = {"cycleway", "footway", "path", "pedestrian", "bridleway", "steps"}
SIGN_C9 = re.compile(r"(?<![A-Z0-9])C0?9(?![0-9])", re.IGNORECASE)


def translate(tags):
    """Geeft de aangepaste tags van een weg of veerboot, of None als er niets verandert."""
    result = dict(tags)
    if "highway" not in tags:
        # Een veerkaartje telt in de kaart als tol. De app mijdt tolwegen, en dan is Texel onbereikbaar.
        if tags.get("route") == "ferry" and "toll" in tags:
            del result["toll"]
            return result
        return None
    microcar = tags.get("microcar")
    if microcar not in ALLOWED and is_forbidden(tags):
        # Alleen auto en bromfiets dicht: zo blijft de weg bestaan en telt hij mee als afslag op een rotonde.
        result["motorcar"] = result["moped"] = result["mofa"] = "no"
    elif microcar in ALLOWED:
        result["motorcar"] = result["moped"] = "yes"
    else:
        # Een verbod of verplicht fietspad voor bromfietsen geldt niet voor een brommobiel.
        for key in ("moped", "mofa"):
            result.pop(key, None)
    return None if result == dict(tags) else result


def is_forbidden(tags):
    if tags.get("microcar") in FORBIDDEN or tags.get("motorroad") == "yes" or tags["highway"] in PATHS:
        return True
    # Alleen Nederlandse borden: in België betekent C9 iets anders.
    return any(key.startswith("traffic_sign") and "NL:" in value.upper() and SIGN_C9.search(value)
               for key, value in tags.items())


def apply(source, target):
    """Schrijft de kaart opnieuw weg en geeft het aantal aangepaste wegen terug."""
    changed = 0
    with osmium.SimpleWriter(str(target), overwrite=True) as writer:
        ways = (osmium.FileProcessor(str(source))
                .with_filter(osmium.filter.EntityFilter(osmium.osm.WAY))
                .with_filter(osmium.filter.KeyFilter("highway", "route"))
                .handler_for_filtered(writer))
        for way in ways:
            tags = translate({tag.k: tag.v for tag in way.tags})
            if tags is None:
                writer.add(way)
            else:
                writer.add(way.replace(tags=tags))
                changed += 1
    return changed
