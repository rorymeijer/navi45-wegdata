import tempfile
import unittest
from pathlib import Path

import offline


class OfflineTest(unittest.TestCase):
    def test_parts_together_are_the_file(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            source = out / "bron"
            source.write_bytes(bytes(range(250)))
            entry = offline.entry(source, "nl", "map", "2027.01.05", ["bron"], out, limit=100)
            self.assertEqual([part["bytes"] for part in entry["parts"]], [100, 100, 50])
            self.assertEqual(b"".join((out / part["name"]).read_bytes() for part in entry["parts"]), bytes(range(250)))

    def test_missing_country_keeps_its_previous_file(self):
        new = lambda region, version: {"region": region, "kind": "map", "version": version, "credits": [],
                                       "parts": [{"name": f"{region}-{version}.kaart.0", "bytes": 1, "sha256": "x"}]}
        first = offline.catalog([new("nl", "1"), new("be", "1")], None, "https://x")
        second = offline.catalog([new("nl", "2")], first, "https://x")
        self.assertEqual({file["region"]: file["version"] for file in second["files"]}, {"be": "1", "nl": "2"})
        self.assertEqual(second["files"][1]["parts"][0]["url"], "https://x/nl-2.kaart.0")

        third = offline.catalog([new("nl", "3")], second, "https://x")
        present = ["offline.json", "be-1.kaart.0", "nl-1.kaart.0", "nl-2.kaart.0", "nl-3.kaart.0"]
        self.assertEqual(offline.outdated(present, second, third), ["nl-1.kaart.0"])


if __name__ == "__main__":
    unittest.main()
