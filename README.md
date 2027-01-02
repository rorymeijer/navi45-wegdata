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
4. Probeer het eerst op een eigen branch, met alleen het nieuwe land en een buurland bij *landen*. Zo'n proef zet nooit
   iets online. `snelle_wegen.py` laat in het logboek zien welke snelle wegen open blijven; controleer of daar een
   autoweg tussen staat.
5. Voeg de branch samen met `main` en start de workflow. Het land verschijnt zonder app-update in Navi45.

In heuvelachtige landen heeft het profiel *Vlak* hoogtedata nodig (`valhalla_build_elevation`). Die zit er nog niet in.

## Een proefgebied

`proefgebieden.json` bevat gebieden die nog niet in de app horen, zoals Florida. Ze gaan alleen mee als je ze bij *landen*
noemt, bijvoorbeeld `us-fl`, en dan alleen op een eigen branch. Een andere Amerikaanse staat: voeg de staat daar toe en zet
de hoogste toegestane limiet in `MAX_ROAD_SPEED` in `brommobiel.py`. `snelheden.py` laat in het logboek zien bij hoeveel
wegen de limiet bekend is en hoe ver je komt.

## Regels voor brommobielen

`brommobiel.py` past de regels toe voordat de wegdata wordt gemaakt. Bovenaan dat bestand staan de regels en de bronnen.
Testen: `python -m unittest discover -s tests`

`c9-wegen.csv` bevat Nederlandse wegen met bord C9 die in OpenStreetMap nog open staan, met per weg de bron en de datum.
`c9.py` zet ze dicht, behalve als een buurt daardoor onbereikbaar wordt. Een weg die niet meer bestaat of anders heet,
wordt overgeslagen en staat in het logboek. Verwijder een regel uit de lijst als het bord er niet meer staat.
`vergelijk_c9.py` zoekt welke borden nog ontbreken in een gemaakte kaart.

## Laadpunten en afsluitingen

De workflow *Laadpunten en afsluitingen* maakt vier keer per dag twee kleine bestanden van de open data van NDW en zet ze
in de vaste release `verkeer`. `verkeer.py` beschrijft de indeling. Afsluitingen gaan drie dagen vooruit, zodat de app ook
zonder internet nog weet welke wegen dicht zijn. Alleen Nederland. Levert NDW te weinig, dan blijven de vorige bestanden staan.

## Kaart en adressen

De workflow *Kaart en adressen* maakt elke maand per download uit `regions.json` een kaart en een adresbestand, zodat
Navi45 ook daarvoor geen internet nodig heeft. Alles staat in de vaste release `offline`; `offline.json` is de lijst.

- `Kaart.java` bepaalt wat er op de kaart staat. [Planetiler](https://github.com/onthegomap/planetiler) maakt daar met
  `kaart.py` PMTiles van, uit OpenStreetMap.
- `adressen.py` beschrijft de indeling en de bronnen van de adressen.
- `tankstations.py` maakt uit dezelfde kaart een lijst met tankstations waar een brommobiel kan komen, dus zonder die langs
  de snelweg. Kies bij *Run workflow* de soort *tankstations* om alleen die te maken; kaarten en adressen blijven dan gelijk.
  Oudere versies van de app slaan deze soort over.

Buiten main gaat er niets online; de bestanden staan dan een paar dagen bij de run.

## Zelf draaien

```sh
brew install osmium-tool # op Linux: apt install osmium-tool
pip install -r requirements.txt
python build.py --version test --base-url https://example.com --only nl,be,de
```

## Licentie van de data

© OpenStreetMap-bijdragers, beschikbaar onder de [Open Database License](https://www.openstreetmap.org/copyright).

De adressen komen uit [Overture Maps](https://docs.overturemaps.org/attribution/); elk adresbestand noemt zijn bronnen.

`c9-wegen.csv` is samengesteld met gegevens van:

- [NDW, verkeersborden](https://docs.ndw.nu/en/data-uitwisseling/interface-beschrijvingen/verkeersborden-api/)
- [Provincie Gelderland, geslotenverklaringen op provinciale wegen](https://data.overheid.nl/dataset/6304-verkeer--gesloten-verklaringen-op-provinciale-wegen--provincie-gelderland) (publiek domein)

Laadpunten en afsluitingen: [NDW open data](https://docs.ndw.nu/algemeen/data-gebruiksvoorwaarden/), CC0 1.0.
