# Wegdata voor Navi45

Navi45 berekent routes op het toestel. Deze repository maakt de wegdata die de app daarvoor downloadt.
De bestanden staan online als [GitHub-release](https://github.com/rorymeijer/navi45-wegdata/releases).

## Verversen

De workflow *Wegdata maken* draait elke maand. Je kunt hem ook zelf starten via *Actions* > *Wegdata maken* > *Run workflow*.
GitHub zet een maandelijkse taak uit als er 60 dagen niets in de
repository verandert; je krijgt daar een mail over en kunt hem met één klik weer aanzetten.

Alle landen worden samen gemaakt, want alleen dan werken ritten over de grens. In de app downloadt iemand per land;
Duitsland en Frankrijk zijn verdeeld in landsdelen, omdat ze anders te groot zijn voor een telefoon.
Mislukt de workflow meteen bij het downloaden, start hem dan opnieuw: Geofabrik weigert soms een GitHub-computer.

## Een land toevoegen

1. Voeg het land toe aan `regions.json`. `source` en `areas` zijn de namen op https://download.geofabrik.de/europe.html
   Een download mag uit meerdere gebieden bestaan.
2. Voeg in `routes.json` minstens één rit in het land toe, en één over de grens. Ritten onder `detour` moeten juist
   omrijden, omdat de kortste weg verboden is. Klopt een rit niet, dan wordt er niets gepubliceerd.
3. Zoek de regels voor brommobielen in dat land op en verwerk ze in `brommobiel.py`.
4. Start de workflow. Het land verschijnt zonder app-update in Navi45.

In heuvelachtige landen heeft het profiel *Vlak* hoogtedata nodig (`valhalla_build_elevation`). Die zit er nog niet in.

## Regels voor brommobielen

`brommobiel.py` past de regels toe voordat de wegdata wordt gemaakt. Bovenaan dat bestand staan de regels en de bronnen.
Testen: `python tests/test_brommobiel.py`

## Zelf draaien

```sh
brew install osmium-tool # op Linux: apt install osmium-tool
pip install -r requirements.txt
python build.py --version test --base-url https://example.com --only nl,be,de
```

## Licentie van de data

© OpenStreetMap-bijdragers, beschikbaar onder de [Open Database License](https://www.openstreetmap.org/copyright).
