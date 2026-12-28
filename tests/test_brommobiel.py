import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from brommobiel import is_useless, translate  # noqa: E402


class BrommobielTest(unittest.TestCase):
    def assert_closed(self, country, **tags):
        result = translate(tags, country)
        self.assertEqual((result["motorcar"], result["moped"]), ("no", "no"))

    def test_overal_geen_autoweg_fietspad_of_verboden_weg(self):
        for country in ("nl", "be", "de", "fr"):
            self.assert_closed(country, highway="trunk", motorroad="yes")
            self.assert_closed(country, highway="cycleway", moped="designated")
            self.assert_closed(country, highway="secondary", microcar="no")

    def test_nederlands_bord_c9(self):
        self.assert_closed("nl", highway="primary", traffic_sign="NL:C09")
        self.assert_closed("nl", highway="primary", **{"traffic_sign:forward": "NL:C2,C9"})
        self.assert_closed("nl", highway="primary", agricultural="no", moped="no", bicycle="no")

    def test_bromfietsverbod_verschilt_per_land(self):
        road = {"highway": "secondary", "moped": "no"}
        self.assertEqual(translate(road, "nl"), {"highway": "secondary"})
        self.assertEqual(translate(road, "de"), {"highway": "secondary"})
        self.assert_closed("be", **road)
        self.assert_closed("es", **road)

    def test_landen_waar_trunk_een_autoweg_is(self):
        for country in ("it", "dk", "hu"):
            self.assert_closed(country, highway="trunk")
            self.assert_closed(country, highway="trunk_link")
        self.assertIsNone(translate({"highway": "trunk"}, "fr"))

    def test_poolse_ekspresowe_wegen(self):
        self.assert_closed("pl", highway="trunk", ref="S7")
        self.assert_closed("pl", highway="trunk", ref="7;S7")
        self.assert_closed("pl", highway="trunk_link", ref="S8b")
        for tags in ({"highway": "trunk", "ref": "7"}, {"highway": "secondary", "ref": "DS7"}, {"highway": "trunk"}):
            self.assertIsNone(translate(tags, "pl"))
        self.assertIsNone(translate({"highway": "trunk", "ref": "S7"}, "se"))

    def test_snelwegnummers_in_slowakije_en_slovenie(self):
        self.assert_closed("sk", highway="trunk", ref="R1")
        self.assert_closed("si", highway="trunk", ref="H4")
        self.assert_closed("hr", highway="trunk", ref="A7")
        for country, ref in (("sk", "18"), ("cz", "35"), ("si", "6"), ("hr", "D8"), ("mk", "A1"), ("de", "R1")):
            self.assertIsNone(translate({"highway": "trunk", "ref": ref}, country))

    def test_autowegen_in_noord_europa(self):
        for country in ("se", "no", "fi"):
            self.assert_closed(country, highway="trunk", motorroad="yes")
            self.assert_closed(country, highway="primary", moped="no")
            self.assertIsNone(translate({"highway": "trunk", "maxspeed": "100"}, country))

    def test_noorse_tolpunten_zijn_gratis_voor_mopeds(self):
        self.assertEqual(translate({"highway": "primary", "toll": "yes"}, "no"), {"highway": "primary"})
        # Op een particuliere bomveg betaal je wel.
        self.assertIsNone(translate({"highway": "unclassified", "toll": "yes"}, "no"))
        self.assertIsNone(translate({"highway": "primary", "toll": "yes"}, "se"))
        self.assert_closed("no", highway="trunk", motorroad="yes", toll="yes")

    def test_opritten_en_onverharde_landwegen_vervallen(self):
        self.assertTrue(is_useless({"highway": "service", "service": "driveway"}))
        self.assertTrue(is_useless({"highway": "track"}))
        self.assertTrue(is_useless({"highway": "track", "tracktype": "grade3"}))
        for tags in ({"highway": "track", "tracktype": "grade1"}, {"highway": "service"}, {"route": "ferry"}):
            self.assertFalse(is_useless(tags))

    def test_uitzondering_voor_brommobielen(self):
        result = translate({"highway": "primary", "traffic_sign": "NL:C9", "microcar": "yes"}, "nl")
        self.assertEqual((result["motorcar"], result["moped"]), ("yes", "yes"))

    def test_veerboot_is_geen_tolweg(self):
        self.assertEqual(translate({"route": "ferry", "toll": "yes"}, "nl"), {"route": "ferry"})
        self.assertEqual(translate({"highway": "service", "toll": "yes"}, "nl"), {"highway": "service"})
        self.assertIsNone(translate({"highway": "primary", "toll": "yes"}, "nl"))
        self.assertIsNone(translate({"route": "ferry"}, "nl"))
        self.assertIsNone(translate({"route": "bus", "toll": "yes"}, "nl"))

    def test_andere_borden_en_gewone_wegen_blijven_gelijk(self):
        for tags in ({"highway": "tertiary"}, {"highway": "primary", "traffic_sign": "NL:C15"},
                     {"highway": "primary", "traffic_sign": "BE:C9"}, {"highway": "service", "access": "private"},
                     {"highway": "primary", "agricultural": "no"}):
            self.assertIsNone(translate(tags, "nl"))


if __name__ == "__main__":
    unittest.main()
