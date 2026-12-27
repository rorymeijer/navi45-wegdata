import sys
import tempfile
import unittest
from pathlib import Path

import osmium

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from brommobiel import apply  # noqa: E402
from c9 import closed_ways, keep_open, read_list  # noqa: E402

# Punten op een raster van ongeveer 100 meter. Weg 1 is de N1, met links en rechts gewone wegen.
WAYS = {
    1: ([1, 2, 3], {"highway": "primary", "ref": "N1"}),
    2: ([1, 4, 5, 6, 3], {"highway": "tertiary"}),
}


class C9Test(unittest.TestCase):
    def map(self, extra=None):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "kaart.osm.pbf"
        with osmium.SimpleWriter(str(path)) as writer:
            for node in range(1, 30):
                writer.add_node(osmium.osm.mutable.Node(id=node, location=(5 + node % 7 * 0.0015, 52 + node // 7 * 0.001)))
            for way, (nodes, tags) in sorted({**WAYS, **(extra or {})}.items()):
                writer.add_way(osmium.osm.mutable.Way(id=way, nodes=nodes, tags=tags))
        return path

    def test_lijst_is_leesbaar(self):
        self.assertGreater(len(read_list()), 500)
        self.assertTrue(all(read_list().values()))

    def test_weg_gaat_dicht(self):
        source = self.map()
        self.assertEqual(closed_ways(source, {1: {"N1"}}), {1})
        target = source.with_name("uit.osm.pbf")
        apply(source, target, "nl", {}, {1})
        tags = {way.id: dict(way.tags) for way in osmium.FileProcessor(str(target), osmium.osm.WAY)}
        self.assertEqual((tags[1]["motorcar"], tags[1]["moped"]), ("no", "no"))
        self.assertNotIn("motorcar", tags[2])

    def test_andere_naam_of_verdwenen_weg_blijft_open(self):
        self.assertEqual(closed_ways(self.map(), {1: {"N2"}, 99: {"N1"}}), set())

    def test_toestemming_gaat_voor(self):
        allowed = {1: ([1, 2, 3], {"highway": "primary", "ref": "N1", "microcar": "yes"})}
        self.assertEqual(closed_ways(self.map(allowed), {1: {"N1"}}), set())

    def test_buurt_blijft_bereikbaar(self):
        village = {3: ([2, 9, 10, 17], {"highway": "residential"})}
        self.assertEqual(closed_ways(self.map(village), {1: {"N1"}}), set())

    def test_erf_of_los_stuk_hoofdweg_houdt_de_weg_niet_open(self):
        for kind in ("service", "primary", "secondary_link"):
            stub = {3: ([2, 9, 10, 17], {"highway": kind})}
            self.assertEqual(closed_ways(self.map(stub), {1: {"N1"}}), {1})

    def test_kortste_verbinding_blijft_open(self):
        areas = {1: ("buurt", "stad"), 3: ("buurt", "dorp"), 5: ("buurt", "stad")}
        self.assertEqual(keep_open(areas, {10: (50, [1, 2]), 11: (60, [2, 3]), 12: (900, [3, 4]), 13: (5, [4, 5])}), {10, 11})
        self.assertEqual(keep_open({1: ("buurt", "stad"), 5: ("buurt", "stad")}, {10: (50, [1, 2]), 11: (60, [2, 5])}), set())


if __name__ == "__main__":
    unittest.main()
