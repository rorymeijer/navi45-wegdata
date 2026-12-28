import datetime
import io
import json
import unittest
import zlib

import verkeer

MADE = datetime.datetime(2026, 12, 28, 12, 0, tzinfo=datetime.timezone.utc)


def record(identifier, points="52.1 5.1 52.2 5.2", kind="carriagewayClosures", start="2026-12-28T06:00:00Z",
           end="2026-12-29T06:00:00Z", extra=""):
    return f"""<s:situationRecord id="{identifier}">
      <s:source><c:sourceName><c:values><c:value>Gemeente Test</c:value></c:values></c:sourceName></s:source>
      <s:validity><c:overallStartTime>{start}</c:overallStartTime><c:overallEndTime>{end}</c:overallEndTime></s:validity>
      {extra}<s:location><l:posList>{points}</l:posList></s:location>
      <s:roadOrCarriagewayOrLaneManagementType>{kind}</s:roadOrCarriagewayOrLaneManagementType>
    </s:situationRecord>"""


def comment(text):
    return f"<s:generalPublicComment><c:value>{text}</c:value></s:generalPublicComment>"


def closures(*records):
    xml = '<d xmlns:s="urn:s" xmlns:c="urn:c" xmlns:l="urn:l"><s:situation>' + "".join(records) + "</s:situation></d>"
    return verkeer.closures(io.BytesIO(xml.encode()), MADE)["closures"]


def charger(latitude=52.0, longitude=5.0, **connector):
    connector = {"total": 2, "power_max": 11000, "connector_type": "IEC_62196_T2", "connector_format": "SOCKET", **connector}
    return {"geometry": {"type": "Point", "coordinates": [longitude, latitude]},
            "properties": {"address": "Dorpsstraat 1", "operator_name": "Laadbedrijf", "availabilities": [connector]}}


class ClosuresTest(unittest.TestCase):
    def test_both_directions_become_one_line(self):
        found = closures(record("x_AB"), record("x_BA", points="52.2 5.2 52.1 5.1"))
        self.assertEqual([item["both"] for item in found], [1])
        self.assertEqual(found[0]["lat"], [5210000, 10000])

    def test_separate_carriageways_stay_two_lines(self):
        found = closures(record("x_AB"), record("x_BA", points="52.2 5.21 52.1 5.11"))
        self.assertEqual([item["both"] for item in found], [1, 1])

    def test_one_direction(self):
        self.assertEqual([item["both"] for item in closures(record("x_AB"))], [0])
        self.assertEqual([item["both"] for item in closures(record("x"))], [0])

    def test_directions_at_other_times_are_not_both(self):
        found = closures(record("x_AB"), record("x_BA", points="52.2 5.2 52.1 5.1", end="2026-12-28T20:00:00Z"))
        self.assertEqual([item["both"] for item in found], [0, 0])

    def test_closed_road_is_both(self):
        self.assertEqual(closures(record("x", kind="roadClosed"))[0]["both"], 1)

    def test_other_measures_are_left_out(self):
        self.assertEqual(closures(record("x", kind="laneClosures")), [])

    def test_only_what_matters_to_a_car(self):
        lorry = "<s:vehicleType>lorry</s:vehicleType>"
        car = lorry + "<s:vehicleType>car</s:vehicleType>"
        self.assertEqual(closures(record("x", extra=lorry)), [])
        self.assertEqual(len(closures(record("x", extra=car))), 1)

    def test_cycle_path_is_left_out(self):
        self.assertEqual(closures(record("x", extra=comment("Afsluiting fietspad"))), [])
        self.assertEqual(len(closures(record("x", extra=comment("Rijbaan en fietspad dicht")))), 1)

    def test_only_the_coming_days(self):
        self.assertEqual(closures(record("x", start="2027-01-05T06:00:00Z", end="2027-01-06T06:00:00Z")), [])
        self.assertEqual(closures(record("x", start="2026-12-01T06:00:00Z", end="2026-12-28T11:00:00Z")), [])

    def test_times_are_cut_to_the_window(self):
        now = int(MADE.timestamp() // 60)
        self.assertEqual(closures(record("x", end="2027-05-01T06:00:00Z"))[0]["times"], [now, 3 * 24 * 60])

    def test_separate_periods(self):
        extra = "".join(
            f"<c:validPeriod><c:startOfPeriod>2026-12-{day}T20:00:00Z</c:startOfPeriod>"
            f"<c:endOfPeriod>2026-12-{day}T23:00:00Z</c:endOfPeriod></c:validPeriod>" for day in (28, 29))
        start = int(MADE.timestamp() // 60) + 8 * 60
        whole = closures(record("x", end="2026-12-30T06:00:00Z", extra=extra))
        self.assertEqual(whole[0]["times"], [start, 180, 21 * 60, 180])
        # Na het einde van de hele afsluiting telt een losse tijd niet meer mee.
        ended = closures(record("x", end="2026-12-29T21:00:00Z", extra=extra))
        self.assertEqual(ended[0]["times"], [start, 180, 21 * 60, 60])


class ChargersTest(unittest.TestCase):
    def test_plugs(self):
        points = verkeer.chargers({"features": [
            charger(51.0), charger(51.5, connector_format="CABLE"), charger(52.0, connector_type="DOMESTIC_F"),
        ]}, MADE)
        self.assertEqual(points["plugs"], [verkeer.TYPE2_SOCKET, verkeer.TYPE2_CABLE, verkeer.HOUSEHOLD])
        self.assertEqual(points["kw"], [11, 11, 11])
        self.assertEqual(points["operators"], ["Laadbedrijf"])

    def test_fast_charger_and_abroad_are_left_out(self):
        points = verkeer.chargers({"features": [
            charger(connector_type="IEC_62196_T2_COMBO"), charger(48.0),
        ]}, MADE)
        self.assertEqual(points["lat"], [])

    def test_same_place_is_added_up(self):
        points = verkeer.chargers({"features": [charger(), charger(power_max=22000)]}, MADE)
        self.assertEqual((points["count"], points["kw"]), ([4], [22]))

    def test_packed_file_can_be_read(self):
        self.assertEqual(json.loads(zlib.decompress(verkeer.pack({"é": 1}), -15)), {"é": 1})


class TidyTest(unittest.TestCase):
    def test_house_number_goes_after_the_street(self):
        for given, expected in (
            ("39 Gezellenhof", "Gezellenhof 39"),
            ("12A, Kerkstraat", "Kerkstraat 12A"),
            ("Kerkstraat 12", "Kerkstraat 12"),
            ("1e Maasveldstraat 4", "1e Maasveldstraat 4"),
            ("2e Schansstraat", "2e Schansstraat"),
            ("17 Oktoberplein 6", "17 Oktoberplein 6"),
            ("2, 4, Kloosterweg", "2, 4, Kloosterweg"),
            ("3:00 AM Amersfoortsestraatweg", "Amersfoortsestraatweg"),
        ):
            self.assertEqual(verkeer.tidy(given), expected)


if __name__ == "__main__":
    unittest.main()
