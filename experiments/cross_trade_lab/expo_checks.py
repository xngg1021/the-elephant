"""Cross-trade acceptance, using actual artifacts and an independent sink."""
import json
from pathlib import Path
import sys
import tempfile
import unittest


class Expo(unittest.TestCase):
    def test_handoff(self):
        import expo
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "job"
            rows = expo.run(root, self.binary)["events"]
            self.assertEqual([r["state"] for r in rows], [
                "sent", "XML", "COUNT", "sent", "LATE_ARRIVAL", "sent",
                "PLACEHOLDER", "sent", "MISSING_WALL", "sent", "DIMENSION", "sent",
                "DENY", "sent", "returned", "sent", "acknowledged"])
            self.assertEqual([r["new_writes"] for r in rows], [
                1, 0, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0])
            self.assertEqual(rows[0]["cents"], 87300)
            self.assertEqual(rows[0]["arrival"], 8)
            self.assertEqual(rows[4]["arrival"], 11)
            self.assertEqual(rows[6]["ran"], ["translation"])
            self.assertEqual(rows[8]["ran"], ["model"])
            self.assertEqual(rows[10]["ran"], ["measure"])
            self.assertEqual(rows[12]["ran"], ["permit"])
            self.assertEqual(rows[-2]["ran"], [])
            self.assertEqual(len(list((root / "sink").rglob("*.out"))), 8)
            item = json.loads((root / "expo/1.json").read_bytes())
            self.assertTrue(expo.review(root, item["request"], item["outputs"]))
            item["outputs"]["handoff"]["packs"] += 1
            self.assertFalse(expo.review(root, item["request"], item["outputs"]))

    def test_strict_manifest(self):
        import expo
        for raw in ("", "<shipment/>", "<shipment pieces='3' extra='1'/>",
                    "<shipment pieces='0'/>", "<shipment pieces='1.0'/>"):
            self.assertFalse(expo.parse({"manifest": raw})["ok"])
        self.assertEqual(expo.parse({"manifest": "<shipment pieces='3'/>"})["pieces"], 3)


if __name__ == "__main__":
    Expo.binary = Path(sys.argv.pop(1)).resolve()
    unittest.main()
