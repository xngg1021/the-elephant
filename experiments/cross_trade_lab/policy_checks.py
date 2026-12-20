"""CLI trials. Pass the path of the static OPA binary as the only argument."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


class Policy(unittest.TestCase):
    def test_priced_revisions(self):
        import policy
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "review"
            result = policy.run(root, self.binary)
            rows = result["events"]
            self.assertEqual([r["writes"] for r in rows], [1, 0, 1, 0, 1, 0])
            self.assertEqual([r["permit"] for r in rows], [True, False, True, False, True, False])
            self.assertEqual([r["cents"] for r in rows], [40000, 40001, 40000, None, 40000, 40000])
            self.assertEqual([r["state"] for r in rows], ["sent", "DENY"] * 3)
            self.assertEqual(rows[1]["ran"], ["cost", "choice", "policy"])
            self.assertEqual(rows[3]["ran"], ["policy"])
            self.assertEqual(rows[4]["ran"], ["policy", "release"])
            self.assertEqual(rows[5]["ran"], ["policy"])
            record = json.loads((root / "order" / "1.json").read_bytes())
            self.assertTrue(policy.review(record["request"], record["outputs"]))
            record["outputs"]["policy"]["permit"] = False
            self.assertFalse(policy.review(record["request"], record["outputs"]))
            self.assertEqual(len(list((root / "sink").rglob("*.out"))), 3)

    def test_opa_types_and_missing_data(self):
        import policy
        for data in ({}, {"cap": 10}, {"cap": 10, "cents": -1}, {"cap": 10, "cents": 1.5},
                     {"cap": 10, "cents": True}, {"cap": "10", "cents": 1}):
            self.assertFalse(policy.evaluate(self.binary, data))

    def test_cli_failure_stops_dispatch(self):
        import policy
        from boundary import Gate
        from flow import execute
        with tempfile.TemporaryDirectory() as td:
            gate = Gate(Path(td), "C")
            steps = [("policy", "auditor", ("choice", "cap", "include_cents"),
                      lambda view: policy.decide(self.binary, view)),
                     ("release", "dispatcher", ("policy",), policy.release)]
            request = dict(choice={"cents": 40000}, cap=40000, include_cents=True)
            review = lambda _, products: products["release"]["amount"] == 40000
            failures = [(subprocess.CalledProcessError(1, ["opa"]), "ERROR"),
                        (subprocess.TimeoutExpired(["opa"], 5), "TIMEOUT")]
            for error, reason in failures:
                with patch.object(subprocess, "run", side_effect=error):
                    row = execute(gate, steps, review, "order", 1, request, {}, "origin")
                self.assertEqual(row["state"], reason)
                self.assertNotIn("release", row["outputs"])
                self.assertFalse((Path(td) / "sink").exists())
            row = execute(gate, steps, review, "order", 1, request, {}, "origin")
            self.assertEqual(row["state"], "sent")
            self.assertEqual(len(list((Path(td) / "sink").rglob("*.out"))), 1)

    def test_binary_and_bad_process_results(self):
        import policy
        with tempfile.TemporaryDirectory() as td:
            fake = Path(td) / "opa"
            fake.write_bytes(b"invalid")
            with patch.object(subprocess, "run") as invoke:
                with self.assertRaises(ValueError):
                    policy.evaluate(fake, {})
                invoke.assert_not_called()
        with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired(["opa"], 5)):
            with self.assertRaises(TimeoutError):
                policy.evaluate(self.binary, {})
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, b"1", b"")):
            with self.assertRaises(ValueError):
                policy.evaluate(self.binary, {})


if __name__ == "__main__":
    Policy.binary = Path(sys.argv.pop(1)).resolve()
    unittest.main()
