"""Independent fixture contract for the optional evidence sidecar."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class AuditContract(unittest.TestCase):
    def test_verified_refutation_and_mutant(self):
        for finish, deadline in [(11, 12), (12, 12), (9, 17)]:
            with self.subTest(finish=finish, deadline=deadline), tempfile.TemporaryDirectory() as td:
                source = Path(td) / "fixture.json"
                source.write_text(json.dumps(dict(request=dict(deadline=deadline),
                    outputs={"choice": {"ok": True, "id": "Q", "finish": finish},
                             "schedule": {"ok": True, "rows": [{"id": "Q", "finish": finish,
                                             "status":"OPTIMAL","install":[finish - 1, finish]}]}})))
                cmd = [sys.executable, "-I", str(Path(__file__).with_name("sidecar.py")),
                       str(source), str(Path(td) / "audit")]
                summary = json.loads(subprocess.check_output(cmd, timeout=30))
                self.assertTrue(summary["old_input_rejected"] and summary["old_certificate_rejected"])
                self.assertEqual(summary["late_satisfiable"], [False, True])
                self.assertEqual(summary["verified"], [True, True])
                self.assertEqual(summary["lineage"], ["intact", "intact"])
                for i, limit in enumerate([deadline, finish - 1]):
                    self.assertEqual(summary["hours"][i], [finish, limit])
                subprocess.run([*cmd, "--verify"], check=True, timeout=30, capture_output=True)
                payload = json.loads(source.read_bytes())
                payload["outputs"]["choice"]["finish"] -= 1
                source.write_text(json.dumps(payload))
                self.assertNotEqual(subprocess.run([*cmd[:-1], str(Path(td) / "bad")], timeout=30,
                                                    capture_output=True).returncode, 0)
                payload["outputs"]["choice"]["finish"] = finish
                payload["request"]["deadline"] -= 1
                source.write_text(json.dumps(payload))
                self.assertNotEqual(subprocess.run([*cmd, "--verify"], timeout=30, capture_output=True).returncode, 0)


if __name__ == "__main__":
    unittest.main()
