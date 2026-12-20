"""Observe both first delivery and restart. Lock known failures as controls."""
from pathlib import Path
import tempfile
import unittest

from boundary import observe
from symmetry import run, sender


class Symmetry(unittest.TestCase):
    def test_direct_secondary(self):
        refs = ["primary", "secondary", "primary"]
        for variant, count in (("C-repeat", 1), ("C-all", 0)):
            with self.subTest(variant=variant), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                gate = sender(root, variant, refs)
                result = gate.send("order", refs, {},
                                   lambda: gate.store.revoke("secondary", "retired", "source-owner"))
                self.assertEqual(result["policy"], "allow")
                self.assertEqual(observe(root, "order", {})[1], count)

    def test_other_keys(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            refs = ["delivery@1", "offer", "certificate"]
            gate = sender(root, "C-all", refs)
            result = gate.send("delivery/parcel@1", refs, {},
                               lambda: gate.store.revoke("certificate", "retired", "source-owner"))
            self.assertEqual(result["state"], "withdrawn")
            self.assertEqual(observe(root, "delivery/parcel@1", {})[1], 0)
            self.assertEqual(gate.send("unrelated", ["independent"], {})["state"], "sent")

    def test_matrix(self):
        with tempfile.TemporaryDirectory() as td:
            result = run(Path(td) / "matrix")
        self.assertEqual(result["targets"], ["none", "unrelated", "primary", "secondary"])
        cases = {
            "C": ([0, 0], [0, 1]),
            "D": ([1, 0], [1, 1]),
            "C-repeat": ([0, 0], [0, 1]),
            "D-repeat": ([0, 0], [1, 1]),
            "C-all": ([0, 0], [0, 0]),
        }
        self.assertEqual(set(result["variants"]), set(cases))
        for variant, expected in cases.items():
            for mode, outcomes in zip(("host", "direct"), expected):
                row = result["variants"][variant][mode]
                self.assertEqual(row["writes"], [1, 1] + outcomes)
                self.assertEqual(row["retry"][2:], [
                    "recovered" if mode == "direct" and n else "withdrawn" for n in outcomes])


if __name__ == "__main__":
    unittest.main()
