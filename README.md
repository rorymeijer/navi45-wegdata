# Wegdata voor Navi45

Navi45 berekent routes op het toestel. Deze repository maakt de wegdata die de app daarvoor downloadt.
De bestanden staan online als [GitHub-release](https://github.com/rorymeijer/navi45-wegdata/releases).

## Verversen

De workflow *Wegdata maken* draait elke maand. Je kunt hem ook zelf starten via *Actions* > *Wegdata maken* > *Run workflow*.
GitHub zet een maandelijkse taak uit als er 60 dagen niets in de
repository verandert; je krijgt daar een mail over en kunt hem met één klik weer aanzetten.

## Een land toevoegen

Voeg een regel toe aan `regions.json` en start de workflow. Het land verschijnt zonder app-update in Navi45.

- `source`: het `.osm.pbf`-bestand van https://download.geofabrik.de/europe.html
- `testRoute`: start en bestemming binnen het land. Lukt deze route niet, dan wordt er niets gepubliceerd.

- `forbiddenRoutes` (mag ontbreken): ritten die alleen over een verboden weg kunnen, zoals Middelburg–Terneuzen
  door de Westerscheldetunnel. Vindt Valhalla daar toch een route, dan wordt er niets gepubliceerd.

Let op:

- Ritten over de grens werken nog niet: elk land is een los wegennet.
- Splits Duitsland en Frankrijk in deelgebieden. Geef die een eigen `id`, zoals `de-nw`.
- In heuvelachtige landen heeft het profiel *Vlak* hoogtedata nodig (`valhalla_build_elevation`). Die zit er nog niet in.

## Regels voor brommobielen

`brommobiel.py` past de Nederlandse regels toe voordat de wegdata wordt gemaakt. Autowegen, wegen met bord C9 en fiets- en
voetpaden gaan dicht. Wegen waar alleen bromfietsen niet mogen rijden, blijven open. De regels gelden alleen voor Nederland;
zoek ze voor elk nieuw land apart uit.

Testen: `python tests/test_brommobiel.py`

## Zelf draaien

```sh
pip install -r requirements.txt
python build.py --version test --base-url https://example.com
```

## Licentie van de data

© OpenStreetMap-bijdragers, beschikbaar onder de [Open Database License](https://www.openstreetmap.org/copyright).
