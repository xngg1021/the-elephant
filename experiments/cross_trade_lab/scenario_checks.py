"""Integration assertions lock observed counterexamples as well as desired behavior."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


def check_report(arm, summary):
    h = summary["history"]
    assert [s["state"] for s in h] == ["sent", "BUDGET", "sent", "INFEASIBLE", "sent"]
    assert [s["writes"] for s in h] == [1, 0, 1, 0, 1]
    assert h[2]["ran"] == (["choice"] if arm in "CD" else h[0]["ran"])
    assert summary["duplicate_event"] == ["acknowledged", 0]
    f = summary["controls"]
    assert f["gap_primary"]["writes"] == int(arm in "AD")
    assert f["gap_secondary"]["writes"] == f["secondary"]["writes"] == int(arm in "AB")
    for k, row in f.items():
        if k.endswith("_valid"):
            assert row["writes"] == 1, (k, row)
        elif k not in ("gap_primary", "gap_secondary", "secondary"):
            assert row["writes"] == 0, (k, row)
    assert summary["recovery"]["after_write"]["writes"] == (1 if arm in "CD" else 2)
    assert summary["recovery"]["concurrent"]["writes"] == (1 if arm in "CD" else 2)
    assert summary["recovery"]["returned"]["writes"] == 1
    assert summary["recovery"]["uncertain"]["state"] == ("manual" if arm in "CD" else "sent")
    if arm in "BC":
        assert summary["memory"] == ["warn", "allow", "warn", "warn", 1]


class Scenario(unittest.TestCase):
    def test_paired(self):
        from scenarios import compare
        with TemporaryDirectory() as td:
            for arm in "ABCD":
                check_report(arm, compare(Path(td) / arm, arm))


if __name__ == "__main__":
    unittest.main()
