import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from vergelijk_c9 import angle, classify, distance, move, not_applicable  # noqa: E402


def edge(heading=0, metres=5, car=True, moped=True, use="road", kind="primary"):
    access = {"car": car, "moped": moped, "truck": True, "bus": True, "motorcycle": True, "taxi": True}
    return {"heading": heading, "distance": metres, "edge_info": {"names": ["N1"], "way_id": 1},
            "edge": {"access": access, "classification": {"use": use, "classification": kind}}}


class VergelijkC9Test(unittest.TestCase):
    def test_hoek_over_het_noorden(self):
        self.assertEqual(angle(350, 10), 20)

    def test_verplaatsen_en_afstand(self):
        self.assertLess(abs(distance((5, 52), move((5, 52), 90, 200)) - 200), 1)

    def test_onderborden(self):
        self.assertIsNone(not_applicable({}))
        self.assertIsNone(not_applicable({"supplementarySigns": [{"signCode": "OB55"}]}))
        self.assertEqual(not_applicable({"supplementarySigns": [{"signCode": "OB401"}]}), "vooraankondiging")
        self.assertEqual(not_applicable({"conditions": {"exemptions": [{"vehicleType": ["microcar"]}]}}), "brommobiel uitgezonderd")

    def test_soort(self):
        self.assertEqual(classify({"bearing": 0}, [edge()])[0], "open")
        self.assertEqual(classify({"bearing": 0}, [edge(car=False, moped=False)])[0], "al dicht")
        self.assertEqual(classify({"bearing": 0}, [edge(car=False)])[0], "open")
        self.assertEqual(classify({"bearing": 0}, [edge(), edge(metres=9, car=False, moped=False)])[0], "dichte weg ernaast")
        self.assertEqual(classify({"bearing": 180}, [edge()])[0], "geen weg in rijrichting")
        self.assertEqual(classify({}, [edge()])[0], "geen richting")


if __name__ == "__main__":
    unittest.main()
