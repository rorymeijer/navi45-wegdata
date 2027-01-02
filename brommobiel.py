"""Vertaalt de regels voor brommobielen naar toegang die Valhalla begrijpt.

Valhalla kent geen brommobiel. Navi45 vraagt routes op als auto en als bromfiets, en geen van beide klopt:
- een auto mag op een autoweg en voorbij een bord voor langzaam verkeer, een brommobiel niet;
- een bromfiets moet vaak naar het fietspad, terwijl een brommobiel op de rijbaan moet blijven.

Overal: geen autosnelweg, autoweg, fietspad of voetpad.
- Nederland: ook verboden voorbij bord C9. Een verbod voor alleen bromfietsen geldt niet voor een brommobiel.
  https://www.anwb.nl/juridisch-advies/in-het-verkeer/verkeersregels/bijzondere-regels-voor-brommobiel-en-canta
- Duitsland: autowegen zijn alleen voor voertuigen die harder kunnen dan 60 km/u (StVO § 18). Zeichen 255 geldt voor
  Krafträder, Kleinkrafträder en Mofas, dus niet voor een vierwieler.
  https://www.gesetze-im-internet.de/stvo_2013/
- België: een lichte vierwieler is een bromfiets klasse B (wegcode art. 2.17). Autowegen zijn verboden voor bromfietsen
  (art. 22.1) en bord C9 dus ook. https://codex.vlaanderen.be/PrintDocument.ashx?id=1023782
- Italië: ook geen strade a scorrimento veloce en tangenziali. Die staan als `trunk` in de kaart, vaak zonder `motorroad`.
  https://www.lautomobile.aci.it/come-fare-per/microcar-chi-puo-guidarle-dove-e-come/
- Spanje: geen autopistas en autovías, dus geen extra regel nodig.
  https://www.motor16.com/legislacion/microcoches-normativa-carretera-permiso-am/
- Zwitserland: Autobahn en Autostrasse alleen voor voertuigen die minstens 80 km/u kunnen (VRV art. 35). Autostrassen
  staan als `motorroad` in de kaart, dus geen extra regel nodig. https://www.lexfind.ch/tolv/260244/de
- Portugal: geen autoestrada en geen vias reservadas a automóveis e motociclos (Código da Estrada art. 72 en 75).
  Ook die horen als `motorroad` in de kaart te staan.
- Polen: geen autostrada en geen droga ekspresowa (S-wegen), want die zijn niet voor een czterokołowiec (Prawo o ruchu
  drogowym art. 2 pkt 3, 4 en 42b). Een S-weg met één rijbaan staat soms als gewone weg in de kaart; daarom telt ook het
  wegnummer. https://eli.gov.pl/api/acts/DU/2024/1251/text/U/D20241251Lj.pdf
- Zweden: een mopedbil is een moped klass I en mag niet op motorväg en motortrafikled (Trafikförordning 9 kap. 1 §).
  https://www.riksdagen.se/sv/dokument-lagar/dokument/_sfs-1998-1276
- Finland: geen moottoritie en moottoriliikennetie voor voertuigen tot en met 70 km/u (Tieliikennelaki § 58).
  https://data.finlex.fi/api/media/statute/49525/mainPdf/main.pdf
- Noorwegen: een mopedbil is een moped en mag niet op motorvei en motortrafikkvei (trafikkreglene § 4).
  https://vegvesen.no/globalassets/kjoretoy/yrkestransport/traffic-rules---regulations-relating-to-pedestrian-and-vehicle-traffic-.pdf
  Een moped betaalt niet bij automatische tolpunten. De app mijdt tolwegen, dus daar vervalt de tol. Op particuliere
  wegen (bomveg) blijft die staan. https://www.autopass.no/en/user/exemptions/
- Denemarken: motorvej en motortrafikvej alleen voor voertuigen die minstens 50 km/u kunnen en mogen (Færdselsloven
  § 44 en 48). https://www.lovguiden.dk/loven/færdselsloven/kapitel-6
- Tsjechië: dálnice en silnice pro motorová vozidla alleen voor voertuigen vanaf 80 km/u (wet 361/2000 § 35 en 38).
  https://www.epravo.cz/top/zakony/sbirka-zakonu/sb/2000/361/2013-01-01?zalozka=text
- Slowakije: diaľnica alleen vanaf 80 km/u, cesta pre motorové vozidlá vanaf 60 km/u (wet 8/2009 § 35 en 37). Een
  rýchlostná cesta (R-weg) staat als `trunk` in de kaart, dus daar telt het wegnummer.
  https://static.slov-lex.sk/pdf/SK/ZZ/2009/8/ZZ_2009_8_20260101.pdf
- Hongarije: autópálya en autóút alleen voor voertuigen die 60 km/u halen (KRESZ § 37).
  https://njt.jog.gov.hu/jogszabaly/1975-1-20-24
- Slovenië: avtocesta en hitra cesta (H-wegen) alleen voor voertuigen die harder kunnen dan 60 km/u (ZPrCP art. 30).
  http://www.prometni-vestnik.si/wp-content/uploads/2019/07/Zakon-o-pravilih-cestnega-prometa.pdf
- Ook in Bulgarije, Ierland, Litouwen, Moldavië, Montenegro en Servië is de snelweg verboden, en waar die bestaat ook de
  autoweg. Bronnen per land: https://claude.ai/artifact/872asnFxpzkNQ7bpKFxwaC
- Verenigd Koninkrijk en Bosnië: mogelijk geen wettelijk verbod, maar snelwegen worden toch gemeden.
- Florida (proef): een low-speed vehicle mag alleen op wegen met een limiet tot en met 35 mph, en mag snellere wegen
  kruisen. Gemeenten kunnen eigen wegen verbieden; dat staat hier niet in (Florida Statutes 316.2122).
  https://www.flsenate.gov/Laws/Statutes/2026/0316.2122
- Andere landen: niets bevestigd. Buiten Nederland en Duitsland geldt een verbod voor bromfietsen voor de zekerheid ook
  voor brommobielen.
"""
import re

import osmium

ALLOWED = {"yes", "designated", "permissive", "destination"}
FORBIDDEN = {"no", "private", "restricted", "agricultural", "forestry"}
PATHS = {"cycleway", "footway", "path", "pedestrian", "bridleway", "steps"}
SIGN_C9 = re.compile(r"(?<![A-Z0-9])C0?9(?![0-9])", re.IGNORECASE)
# In deze landen geldt een verbod voor bromfietsen niet voor een brommobiel.
MOPED_BAN_IS_SEPARATE = {"nl", "de"}
# Hier staat `trunk` in de kaart voor de autowegen zelf. https://wiki.openstreetmap.org/wiki/Highway:International_equivalence
TRUNK_IS_MOTORROAD = {"it", "dk", "hu"}
OWN_RULES = MOPED_BAN_IS_SEPARATE | TRUNK_IS_MOTORROAD | {"no", "pl", "sk", "si", "hr"}
PUBLIC_ROADS = {road + link for road in ("trunk", "primary", "secondary", "tertiary") for link in ("", "_link")}
# Wegnummers die alleen snelwegen en autowegen hebben: Poolse S-, Slowaakse R-, Sloveense H- en Kroatische A-wegen.
EXPRESSWAY = {country: re.compile(rf"(?:^|;)\s*{letter}\d+[a-z]?\s*(?:;|$)")
              for country, letter in {"pl": "S", "sk": "R", "si": "H", "hr": "A"}.items()}

# Amerikaanse staten: een low-speed vehicle mag alleen op wegen met hoogstens deze limiet, in mijl per uur. Kruisen mag wel.
MAX_ROAD_SPEED = {"us-fl": 35}
# Zonder limiet in de kaart alleen open waar vrijwel altijd 30 of lager geldt. Buiten de bebouwde kom is het namelijk 55.
SLOW_WITHOUT_LIMIT = {"residential", "living_street", "service"}


def speed_limit(tags):
    """De hoogste limiet van een weg in mijl per uur, of None als die niet in de kaart staat."""
    found = [float(number) * (1 if unit else 0.621371)
             for key in ("maxspeed", "maxspeed:forward", "maxspeed:backward")
             for number, unit in re.findall(r"(\d+(?:\.\d+)?)\s*(mph)?", tags.get(key, ""))]
    return max(found, default=None)


def translate(tags, country):
    """Geeft de aangepaste tags van een weg of veerboot, of None als er niets verandert."""
    result = dict(tags)
    if "highway" not in tags:
        # Een veerkaartje telt in de kaart als tol. De app mijdt tolwegen, en dan is Texel onbereikbaar.
        if tags.get("route") == "ferry" and "toll" in tags:
            del result["toll"]
            return result
        return None

    if country == "nl" and tags["highway"] == "service":
        # Op de veerhavens, zoals in Den Helder, staan de opstelstroken als tolweg in de kaart.
        result.pop("toll", None)
    if country == "no" and tags["highway"] in PUBLIC_ROADS:
        result.pop("toll", None)
    microcar = tags.get("microcar")
    if microcar in ALLOWED:
        result["motorcar"] = result["moped"] = microcar
    elif is_forbidden(tags, country):
        # Alleen auto en bromfiets dicht: zo blijft de weg bestaan en telt hij mee als afslag op een rotonde.
        result["motorcar"] = result["moped"] = result["mofa"] = "no"
    else:
        for key in ("moped", "mofa"):
            result.pop(key, None)
    return None if result == dict(tags) else result


def is_forbidden(tags, country):
    if tags.get("microcar") in FORBIDDEN or tags.get("motorroad") == "yes" or tags["highway"] in PATHS:
        return True
    if country in TRUNK_IS_MOTORROAD and tags["highway"] in ("trunk", "trunk_link"):
        return True
    if country in EXPRESSWAY and EXPRESSWAY[country].search(tags.get("ref", "")):
        return True
    if country in MAX_ROAD_SPEED:
        speed = speed_limit(tags)
        if tags["highway"] not in SLOW_WITHOUT_LIMIT if speed is None else speed > MAX_ROAD_SPEED[country]:
            return True
    if country not in MOPED_BAN_IS_SEPARATE:
        return tags.get("moped") == "no"
    if country != "nl":
        return False
    # Bord C9 staat vaak alleen als deze verboden in de kaart. Zonder het landbouwverbod gaat het om een verplicht fietspad.
    if tags.get("agricultural") == "no" and tags.get("moped") == "no":
        return True
    return any(key.startswith("traffic_sign") and "NL:" in value.upper() and SIGN_C9.search(value)
               for key, value in tags.items())


def is_useless(tags):
    """Opritten en onverharde landwegen: geen doorgaande weg, maar samen wel een groot deel van de download."""
    if tags.get("service") == "driveway":
        return True
    return tags.get("highway") == "track" and tags.get("tracktype") != "grade1"


def ways(source):
    return (osmium.FileProcessor(str(source))
            .with_filter(osmium.filter.EntityFilter(osmium.osm.WAY))
            .with_filter(osmium.filter.KeyFilter("highway", "route")))


def own_rules(source, country, closed=()):
    """Wegen waar de regels van dit land anders uitpakken dan elders. Op de grens staan ze ook in de kaart van het buurland."""
    found = set()
    for way in ways(source):
        tags = {tag.k: tag.v for tag in way.tags}
        if way.id in closed or translate(tags, country) != translate(tags, None):
            found.add(way.id)
    return found


def apply(source, target, country, neighbours=None, closed=()):
    """Schrijft de kaart opnieuw weg en geeft het aantal aangepaste wegen terug.

    `neighbours` geeft per weg-id het land waarvan de regels gelden, voor wegen die in meer dan één kaart staan.
    `closed` zijn de Nederlandse wegen die volgens c9.py dicht moeten.
    """
    changed = 0
    with osmium.SimpleWriter(str(target), overwrite=True) as writer:
        for way in ways(source).handler_for_filtered(writer):
            original = {tag.k: tag.v for tag in way.tags}
            if is_useless(original):
                continue
            rules = (neighbours or {}).get(way.id, country)
            tags = translate(original, rules)
            if rules == "nl" and way.id in closed:
                tags = {**(tags or original), "motorcar": "no", "moped": "no", "mofa": "no"}
            if tags is None:
                writer.add(way)
            else:
                writer.add(way.replace(tags=tags))
                changed += 1
    return changed
