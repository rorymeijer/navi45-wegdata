import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from brommobiel import translate  # noqa: E402


class BrommobielTest(unittest.TestCase):
    def assert_closed(self, **tags):
        result = translate(tags)
        self.assertEqual((result["motorcar"], result["moped"]), ("no", "no"))

    def test_autoweg_c9_en_expliciet_verbod_zijn_dicht(self):
        self.assert_closed(highway="trunk", motorroad="yes")
        self.assert_closed(highway="primary", traffic_sign="NL:C09")
        self.assert_closed(highway="primary", **{"traffic_sign:forward": "NL:C2,C9"})
        self.assert_closed(highway="secondary", microcar="no")

    def test_fietspad_waar_bromfietsen_mogen_is_dicht(self):
        self.assert_closed(highway="cycleway", moped="designated")

    def test_rijbaan_waar_bromfietsen_niet_mogen_is_open(self):
        self.assertEqual(translate({"highway": "secondary", "moped": "no"}), {"highway": "secondary"})

    def test_uitzondering_voor_brommobielen(self):
        result = translate({"highway": "primary", "traffic_sign": "NL:C9", "microcar": "yes"})
        self.assertEqual((result["motorcar"], result["moped"]), ("yes", "yes"))

    def test_veerboot_is_geen_tolweg(self):
        self.assertEqual(translate({"route": "ferry", "toll": "yes"}), {"route": "ferry"})
        self.assertIsNone(translate({"route": "ferry"}))
        self.assertIsNone(translate({"route": "bus", "toll": "yes"}))

    def test_andere_borden_en_gewone_wegen_blijven_gelijk(self):
        for tags in ({"highway": "tertiary"}, {"highway": "primary", "traffic_sign": "NL:C15"},
                     {"highway": "primary", "traffic_sign": "BE:C9"}, {"highway": "service", "access": "private"}):
            self.assertIsNone(translate(tags))


if __name__ == "__main__":
    unittest.main()
