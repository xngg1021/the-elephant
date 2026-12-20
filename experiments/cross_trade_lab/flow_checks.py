"""Minimal selective recomputation and return controls, independent of industry wheels."""
import json
from pathlib import Path
import tempfile
import unittest

from boundary import Gate, observe
from flow import execute, release


def make(sample):
    return {"ok": True, "value": sum(sample.values())}


def validate(data, products):
    return all(products[k].get("value") == data[k.lower()] for k in ("X", "Y"))


STEPS = [("X", "alpha", ("x",), make), ("Y", "beta", ("y",), make)]


class Flow(unittest.TestCase):
    def test_history(self):
        for arm in "ABCD":
            with tempfile.TemporaryDirectory() as td:
                gate = Gate(Path(td), arm)

                def run(n, y, role="owner", **kwargs):
                    return execute(gate, STEPS, validate, "work", n, {"x": 3, "y": y},
                                   {"x": "owner", "y": "owner"}, role, **kwargs)

                first = run(1, 1)
                self.assertEqual(first["state"], "sent")
                self.assertEqual(run(2, 2, role="alpha")["state"], "unauthorized")
                second = run(2, 2, returned=True)
                self.assertEqual(second["state"], "returned")
                self.assertEqual(second["ran"], ["Y"] if gate.extra else ["X", "Y"])
                self.assertEqual(release(gate, first, first["approval"])["state"], "late")
                third = run(2, 2)
                self.assertEqual(third["state"], "sent")
                self.assertEqual(run(1, 1)["state"], "late")
                self.assertEqual(run(2, 3)["state"], "conflict")
                self.assertEqual(run(2, 2)["state"], "acknowledged")
                self.assertEqual(run(3, 3, reviewer="alpha")["state"], "self")
                self.assertEqual(observe(gate.root, third["key"], third["payload"]), ("delivered", 1))
                self.assertEqual(len(list((gate.root / "sink").rglob("*.out"))), 2)
                self.assertIn("approval", json.loads((gate.root / "work" / "1.json").read_bytes()))

    def test_same_content_new_revision(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            gate = Gate(root, "B")
            def run(n, value):
                return execute(gate, STEPS, validate, "work", n, {"x": 3, "y": value},
                               {"y": "owner"}, "owner", prepare=True)
            first = run(1, 7)
            self.assertEqual(release(gate, first, first["approval"])["state"], "sent")
            run(2, 8)
            last = run(3, 7)
            self.assertEqual(first["approval"]["output"], last["approval"]["output"])
            cold = Gate(root, "B")
            self.assertEqual(cold.guard.check("dispatch", first["key"]).action, "block")
            self.assertTrue(cold.derived.rows_for(first["refs"][0])[0]["revoked"])
            self.assertEqual(release(cold, last, first["approval"])["state"], "binding")
            self.assertEqual(observe(root, last["key"], last["payload"])[1], 0)
            self.assertEqual(release(cold, last, last["approval"])["state"], "sent")

    def test_malformed(self):
        with tempfile.TemporaryDirectory() as td:
            gate = Gate(Path(td), "C")
            bad = [STEPS[0], ("Y", "beta", ("y",), lambda d: {"ok": True})]
            result = execute(gate, bad, validate, "work", 1, {"x": 1, "y": 7}, {}, "origin")
            self.assertEqual(result["state"], "invalid")
            self.assertFalse((gate.root / "sink").exists())


if __name__ == "__main__":
    unittest.main()
