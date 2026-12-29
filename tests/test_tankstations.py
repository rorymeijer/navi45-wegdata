import datetime
import json
import tempfile
import unittest
import zlib
from pathlib import Path

import osmium
from osmium.osm.mutable import Node, Way

import tankstations

MADE = datetime.datetime(2027, 1, 5, tzinfo=datetime.timezone.utc)


def station(name="", lat=52.0, lon=5.0, **fields):
    return {"lat": lat, "lon": lon, "flags": 0, "name": name, "street": "", "place": "", **fields}


class UsableTest(unittest.TestCase):
    def test_only_public_stations_for_cars(self):
        self.assertTrue(tankstations.is_usable({"amenity": "fuel"}))
        self.assertTrue(tankstations.is_usable({"fuel:diesel": "yes", "fuel:lpg": "yes"}))
        self.assertFalse(tankstations.is_usable({"access": "private"}))
        self.assertFalse(tankstations.is_usable({"hgv": "only"}))
        self.assertFalse(tankstations.is_usable({"fuel:lpg": "yes", "fuel:diesel": "no"}))
        self.assertFalse(tankstations.is_usable({"fuel:HGV_diesel": "yes"}))
        self.assertFalse(tankstations.is_usable({"seamark:type": "small_craft_facility"}))

    def test_flags(self):
        self.assertEqual(tankstations.flags({"fuel:diesel": "yes", "opening_hours": "24/7"}), 5)
        self.assertEqual(tankstations.flags({"fuel:diesel": "no"}), 2)
        self.assertEqual(tankstations.flags({"opening_hours": "Mo-Fr 07:00-19:00"}), 0)


class ReachableTest(unittest.TestCase):
    """Een dorpsweg van ruim 6 km, een snelweg ernaast met een verzorgingsplaats, en drie tankstations."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.source = Path(self.folder.name) / "kaart.osm.pbf"
        nodes = {1: (5.0, 52.0), 2: (5.05, 52.0), 3: (5.1, 52.0), 4: (5.0, 52.01), 5: (5.05, 52.01), 6: (5.1, 52.01),
                 50: (5.0, 52.05), 51: (5.1, 52.05), 52: (5.0, 52.08), 53: (5.1, 52.08), 7: (5.05, 52.0105), 8: (5.055, 52.01), 20: (5.049, 52.0003), 21: (5.049, 52.0)}
        ways = [(1, [1, 21, 2, 3], {"highway": "tertiary", "name": "Dorpsweg"}),
                (2, [4, 5, 8, 6], {"highway": "motorway", "ref": "A1"}),
                (3, [5, 7, 8], {"highway": "service"}),
                (4, [21, 20], {"highway": "service"}),
                (5, [50, 51], {"highway": "secondary", "ref": "N1"}),
                (6, [52, 53], {"highway": "tertiary", "motorcar": "no"})]
        with osmium.SimpleWriter(str(self.source)) as writer:
            for number, place in nodes.items():
                writer.add_node(Node(id=number, location=place))
            writer.add_node(Node(id=30, location=(5.0491, 52.0004), tags={"amenity": "fuel", "brand": "Tango"}))
            writer.add_node(Node(id=31, location=(5.0501, 52.0106), tags={"amenity": "fuel", "brand": "Shell"}))
            writer.add_node(Node(id=32, location=(5.07, 52.005), tags={"amenity": "fuel", "brand": "Nergens"}))
            writer.add_node(Node(id=33, location=(5.05, 52.0502), tags={"amenity": "fuel", "brand": "Aan een lange rechte weg"}))
            writer.add_node(Node(id=34, location=(5.05, 52.0802), tags={"amenity": "fuel", "brand": "Verboden voor auto's"}))
            # Als vlak getekend.
            for number, place in {40: (5.02, 52.0001), 41: (5.0204, 52.0001), 42: (5.0204, 52.0003), 43: (5.02, 52.0003)}.items():
                writer.add_node(Node(id=number, location=place))
            for number, refs, tags in ways:
                writer.add_way(Way(id=number, nodes=refs, tags=tags))
            writer.add_way(Way(id=9, nodes=[40, 41, 42, 43, 40], tags={
                "amenity": "fuel", "name": "Garage Jansen", "addr:street": "Kerkstraat", "addr:housenumber": "2", "addr:city": "Dorp"}))

    def tearDown(self):
        self.folder.cleanup()

    def test_motorway_stations_are_left_out(self):
        found = tankstations.read_stations(self.source)
        self.assertEqual(sorted(item["name"] for item in found), ["Aan een lange rechte weg", "Garage Jansen", "Nergens", "Shell", "Tango", "Verboden voor auto's"])
        kept = {item["name"]: item for item in tankstations.reachable_stations(found, tankstations.Roads(self.source, "nl"))}
        self.assertEqual(sorted(kept), ["Aan een lange rechte weg", "Garage Jansen", "Tango"])
        self.assertEqual(kept["Tango"]["street"], "Dorpsweg")
        self.assertEqual((kept["Garage Jansen"]["street"], kept["Garage Jansen"]["place"]), ("Kerkstraat 2", "Dorp"))
        self.assertAlmostEqual(kept["Garage Jansen"]["lon"], 5.0202, 5)

    def test_most_specific_access_counts(self):
        self.assertTrue(tankstations.is_closed({"vehicle": "no"}))
        self.assertTrue(tankstations.is_closed({"access": "yes", "motorcar": "no"}))
        self.assertFalse(tankstations.is_closed({"access": "private", "motor_vehicle": "destination"}))
        self.assertFalse(tankstations.is_closed({"access": "no", "microcar": "yes"}))


class TableTest(unittest.TestCase):
    def test_columns_match(self):
        content = tankstations.table([station("Shell", 52.1), station("Esso", 52.0, street="Weg 1")], MADE)
        self.assertEqual(content["lat"], [5200000, 10000])
        self.assertEqual([content["names"][number] for number in content["name"]], ["Esso", "Shell"])
        self.assertEqual([content["streets"][number] for number in content["street"]], ["Weg 1", ""])
        self.assertEqual(json.loads(zlib.decompress(tankstations.pack(content), -15)), content)

    def test_same_station_is_kept_once(self):
        content = tankstations.table([station("Shell", street="Weg 1"), station("", 52.0002, flags=1), station("Esso", 52.0001)], MADE)
        self.assertEqual(sorted(content["names"][number] for number in content["name"]), ["Esso", "Shell"])


if __name__ == "__main__":
    unittest.main()
