import tempfile
import unittest
from pathlib import Path

import brommobiel
import landen
import snelheden

NODES = {1: (28.0, -82.0), 2: (28.0, -81.99), 3: (28.0, -81.98), 4: (28.0, -81.97), 5: (28.01, -81.98)}


def closed(**tags):
    return brommobiel.is_forbidden(tags, "us-fl")


class Florida(unittest.TestCase):
    def test_maximumsnelheid_lezen(self):
        for text, mph in (("35 mph", 35), ("35mph", 35), ("45 mph;35 mph", 45), ("56", 34.8), ("signals", None)):
            found = brommobiel.speed_limit({"maxspeed": text})
            self.assertEqual(found if found is None else round(found, 1), mph, text)
        self.assertIsNone(brommobiel.speed_limit({}))
        self.assertEqual(brommobiel.speed_limit({"maxspeed:forward": "30 mph", "maxspeed:backward": "40 mph"}), 40)

    def test_alleen_wegen_tot_35_mijl_per_uur(self):
        self.assertFalse(closed(highway="primary", maxspeed="35 mph"))
        self.assertTrue(closed(highway="primary", maxspeed="40 mph"))
        self.assertTrue(closed(highway="residential", maxspeed="45 mph"))

    def test_zonder_limiet_bij_twijfel_dicht(self):
        for road in ("trunk", "primary", "secondary", "tertiary", "unclassified", "primary_link", "road"):
            self.assertTrue(closed(highway=road), road)
        for road in ("residential", "living_street", "service"):
            self.assertFalse(closed(highway=road), road)

    def test_in_europa_verandert_niets(self):
        self.assertFalse(brommobiel.is_forbidden({"highway": "primary"}, "de"))
        self.assertFalse(brommobiel.is_forbidden({"highway": "trunk", "maxspeed": "70 mph"}, "gb"))

    def test_proefgebied_gaat_alleen_mee_als_het_wordt_genoemd(self):
        self.assertNotIn("us-fl", [country["country"] for country in landen.load()])
        self.assertEqual([country["country"] for country in landen.load("nl,us-fl")], ["nl", "us-fl"])

    def test_losse_stukken_open_weg(self):
        """Een snelle weg oversteken mag, erover rijden niet."""
        roads = {10: ([1, 2], "residential", None), 11: ([2, 3], "primary", "45 mph"),
                 12: ([3, 4], "residential", None), 13: ([3, 5], "residential", "25 mph")}
        lines = [f"n{i} v1 x{lon} y{lat}" for i, (lat, lon) in NODES.items()]
        lines += [f"w{i} v1 Thighway={kind}" + (f",maxspeed={speed.replace(' ', '%20%')}" if speed else "")
                  + " N" + ",".join(f"n{n}" for n in nodes) for i, (nodes, kind, speed) in roads.items()]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "us-fl.osm.opl"
            path.write_text("\n".join(lines) + "\n")
            table, pieces = snelheden.measure(path, "us-fl")
        self.assertEqual(len(pieces), 2)
        self.assertGreater(pieces[0][0], pieces[1][0])
        self.assertAlmostEqual(table["residential"]["zonder limiet"], 1.96, delta=0.05)
        self.assertAlmostEqual(table["primary"]["boven 35"], 0.98, delta=0.05)


if __name__ == "__main__":
    unittest.main()
