"""Frozen-host transfer controls. Run with the lab wheels."""
import json
from pathlib import Path
import tempfile
import unittest


class Edition(unittest.TestCase):
    def test_two_lanes(self):
        import edition
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "transfer"
            report = edition.run(root)
            self.assertTrue(report["parallel"])
            rows = report["events"]
            self.assertEqual([r["state"] for r in rows], [
                "sent", "PLACEHOLDER", "PLACEHOLDER", "sent", "DIMENSIONS", "returned", "sent"])
            self.assertGreater(rows[1]["babel_errors"], 0)
            self.assertEqual(rows[2]["babel_errors"], 0)
            self.assertEqual(rows[2]["missing"], ["book"])
            self.assertEqual([row["ran"] for row in rows], [
                ["proof", "preflight", "merge"], ["proof"], ["proof"], ["proof", "merge"],
                ["preflight"], ["preflight", "merge"], []])
            self.assertEqual([r["writes"] for r in rows], [1, 0, 0, 1, 0, 0, 1])
            self.assertEqual(rows[4]["pixels"], [255, 96])
            self.assertEqual(len(list((root / "sink").rglob("*.out"))), 3)
            row = json.loads((root / "edition" / "6.json").read_bytes())
            self.assertTrue(edition.review(root, row["request"], row["outputs"]))
            (root / "merged" / row["outputs"]["merge"]["file"]).write_bytes(b"bad bytes")
            self.assertFalse(edition.review(root, row["request"], row["outputs"]))


if __name__ == "__main__":
    unittest.main()
