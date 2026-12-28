import json
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

import adressen


class Reader:
    """Leest een bestand terug zoals de app dat doet."""

    def __init__(self, data):
        assert data[:4] == b"N45A"
        size = struct.unpack_from("<I", data, 4)[0]
        self.header = json.loads(data[8:8 + size])
        self.blocks = {name: data[8 + size + start:8 + size + start + length]
                       for name, (start, length) in self.header["blokken"].items()}
        self.places = self.blocks["plaatsen"].decode().splitlines()
        self.names = self.blocks["straatnamen"].decode().splitlines()
        self.info = list(struct.iter_unpack("<IiiII", self.blocks["straatinfo"]))

    def houses(self):
        offsets = [o[0] for o in struct.iter_unpack("<I", self.blocks["huizenindex"])]
        street, result = 0, []
        for start, end in zip(offsets, offsets[1:]):
            self.data, self.at = zlib.decompress(self.blocks["huizen"][start:end], -15), 0
            while self.at < len(self.data):
                name, x, y, houses = self.text(), *self.info[street][1:3], []
                for _ in range(self.varint()):
                    code, number = self.text(), 0
                    for _ in range(self.varint()):
                        number += self.signed()
                        suffix = self.text()
                        x, y = x + self.signed(), y + self.signed()
                        houses.append((number, suffix, x, y, code))
                result.append((name, houses))
                street += 1
        return result

    def varint(self):
        value = shift = 0
        while True:
            byte = self.data[self.at]
            self.at += 1
            value |= (byte & 127) << shift
            shift += 7
            if byte < 128:
                return value

    def signed(self):
        value = self.varint()
        return -(value >> 1) - 1 if value & 1 else value >> 1

    def text(self):
        size = self.varint()
        self.at += size
        return self.data[self.at - size:self.at].decode()


def write(streets, villages=(), roads=()):
    with tempfile.TemporaryDirectory() as folder:
        target = Path(folder) / "test.adressen"
        adressen.write_index(streets, list(villages), "nl", target, ["bron"], "2026", roads)
        return Reader(target.read_bytes())


class NamesTest(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(adressen.normalize("'s-Gravenhage"), "s gravenhage")
        self.assertEqual(adressen.normalize("Straße des 17. Juni"), "strasse des 17 juni")
        self.assertEqual(adressen.normalize("Curaçaostraat / Łódź"), "curacaostraat lodz")

    def test_capitals(self):
        self.assertEqual(adressen.tidy("RUE DE LA PAIX"), "Rue de la Paix")
        self.assertEqual(adressen.tidy("De Meern"), "De Meern")

    def test_house_number(self):
        self.assertEqual(adressen.house("12bis", None), (12, "bis"))
        self.assertEqual(adressen.house("12", "A"), (12, "A"))
        self.assertEqual(adressen.house("12", "204"), (12, ""))
        self.assertIsNone(adressen.house("z.n.", None))


class IndexTest(unittest.TestCase):
    def test_houses_survive(self):
        houses = [(1, "", 512_000, 5_209_000, "3581KK"), (12, "bis", 512_010, 5_208_990, "3581KK"), (3, "", 511_990, 5_209_005, "3581KL")]
        reader = write([("Utrecht", "Kerkstraat", houses)])
        [(name, found)] = reader.houses()
        self.assertEqual(name, "Kerkstraat")
        self.assertEqual(sorted(found), sorted(houses))
        self.assertEqual(reader.names, [" kerkstraat"])
        codes = [c[0] for c in struct.iter_unpack("<II", reader.blocks["postcodes"])]
        self.assertEqual(codes, sorted(adressen.dutch_postcode(c) for c in ("3581KK", "3581KL")))

    def test_more_streets_than_one_chunk(self):
        streets = [("Utrecht", f"Straat {i:04}", [(i, "", 512_000 + i, 5_209_000, "")]) for i in range(1, 301)]
        found = write(streets).houses()
        self.assertEqual(len(found), 300)
        self.assertEqual(found[299], ("Straat 0300", [(300, "", 512_300, 5_209_000, "")]))

    def test_same_name_twice_in_one_town(self):
        houses = [(1, "", 500_000, 5_200_000, "1000AA"), (1, "", 510_000, 5_200_000, "2000AA")]
        self.assertEqual(len(write([("Ergens", "Dorpsstraat", houses)]).houses()), 2)

    def test_road_without_addresses(self):
        streets = [("Utrecht", "Kerkstraat", [(1, "", 512_000, 5_209_000, "")])]
        # De eerste is dezelfde straat, een stukje verderop. De tweede ligt in een ander dorp.
        roads = [("Kerkstraat", 512_900, 5_209_000), ("Kerkstraat", 530_000, 5_209_000), ("Zandpad", 512_000, 5_209_000)]
        self.assertEqual([name for name, _ in write(streets, roads=roads).houses()], ["Kerkstraat", "Kerkstraat", "Zandpad"])

    def test_town_with_two_names(self):
        streets = [("'s-Gravenhage", f"Straat {i}", [(1, "", 431_000 + i, 5_208_000, "")]) for i in range(5)]
        reader = write(streets, villages=[("Den Haag", 431_000, 5_208_000, 500_000)])
        self.assertIn("Den Haag\tden haag|s gravenhage", reader.places)

    def test_a_download_can_cover_two_countries(self):
        island = {"country": "gg", "downloads": [{"id": "kanaaleilanden", "codes": ["GG", "JE"], "areas": ["guernsey-jersey"]}]}
        self.assertEqual(adressen.country_codes(island), ["gg", "je"])
        self.assertEqual(adressen.country_codes({"country": "mc", "downloads": [{"id": "mc", "areas": ["monaco"]}]}), ["mc"])


if __name__ == "__main__":
    unittest.main()
