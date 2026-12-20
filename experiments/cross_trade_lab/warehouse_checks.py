"""Test dock and measurement products, including actual independent delivery counts."""
import json
from pathlib import Path
import tempfile
import unittest


class Warehouse(unittest.TestCase):
    def test_handovers(self):
        import warehouse
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "test"
            rows = warehouse.run(root)["events"]
            self.assertEqual([r["state"] for r in rows], [
                "sent", "DIMENSION", "sent", "STAGING", "sent", "LATE", "returned", "sent"])
            self.assertEqual([r["writes"] for r in rows], [1, 0, 1, 0, 1, 0, 0, 1])
            self.assertEqual([r["ran"] for r in rows], [
                ["queue", "measure", "dispatch"], ["measure"], ["measure", "dispatch"],
                ["measure", "dispatch"], ["measure", "dispatch"], ["queue", "dispatch"],
                ["queue", "dispatch"], []])
            self.assertEqual(rows[0]["wait_h"], [0, 2, 4])
            self.assertEqual((rows[0]["queued_h1"], rows[0]["unfinished_h1"]), (2, 3))
            self.assertEqual((rows[0]["cm"], rows[0]["stage_cm"]), (200, 400))
            self.assertEqual(rows[3]["stage_cm"], 600)
            self.assertEqual(rows[5]["clear_h"], 7)
            self.assertEqual(len(list((root / "sink").rglob("*.out"))), 4)
            event = json.loads((root / "dock" / "7.json").read_bytes())
            self.assertTrue(warehouse.review(event["request"], event["outputs"]))
            for step, key, changed in [("queue", "wait_h", [0, 2, 5]), ("measure", "cm", 200.0),
                                       ("dispatch", "stage_cm", 399), ("dispatch", "clear_h", 5)]:
                copy = json.loads(json.dumps(event["outputs"]))
                copy[step][key] = changed
                self.assertFalse(warehouse.review(event["request"], copy))

    def test_boundary(self):
        import warehouse
        q = warehouse.queue_plan({"hours": [1, 3, 2]})
        self.assertEqual(q["wait_h"], [0, 1, 4])
        self.assertEqual((q["queued_h1"], q["unfinished_h1"]), (1, 2))
        self.assertEqual(warehouse.measure({"size": 2, "unit": "s"})["reason"], "DIMENSION")
        self.assertEqual(warehouse.measure({"size": 199, "unit": "cm"})["cm"], 199)
        self.assertFalse(warehouse.measure({"size": True, "unit": "m"})["ok"])
        self.assertFalse(warehouse.queue_plan({"hours": [1, -1, 1]})["ok"])


if __name__ == "__main__":
    unittest.main()
