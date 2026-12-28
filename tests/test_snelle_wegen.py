import sys
import tempfile
import unittest
from pathlib import Path

import osmium

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from snelle_wegen import measure  # noqa: E402


class SnelleWegenTest(unittest.TestCase):
    def test_meet_open_en_gesloten_wegen(self):
        roads = [{"highway": "trunk", "ref": "7", "maxspeed": "100"}, {"highway": "trunk", "ref": "S7", "maxspeed": "100"},
                 {"highway": "primary", "ref": "8", "maxspeed": "50"}, {"highway": "residential"}]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "pl.osm.pbf"
            with osmium.SimpleWriter(str(path)) as writer:
                writer.add_node(osmium.osm.mutable.Node(id=1, location=(20.0, 52.0)))
                writer.add_node(osmium.osm.mutable.Node(id=2, location=(20.0, 53.0)))
                for number, tags in enumerate(roads, 1):
                    writer.add_way(osmium.osm.mutable.Way(id=number, nodes=[1, 2], tags=tags))
            fast_open, open_trunk, closed = measure(path, "pl")
        self.assertEqual(list(fast_open), ["7 (trunk)"])
        self.assertEqual(list(open_trunk), ["7 (trunk)"])
        self.assertEqual(list(closed), ["S7 (trunk)"])
        self.assertAlmostEqual(fast_open["7 (trunk)"], 111, delta=1)


if __name__ == "__main__":
    unittest.main()
