"""Native checks. No optional kernels, external inputs or network required."""
from pathlib import Path
import sys

import pytest


@pytest.fixture
def lab(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parent))
    import claim_release
    return claim_release


def test_binding(lab, tmp_path):
    memo = dict(key="memo/a", refs=["source", "report"], payload={"version": 1})
    for refs in ([], ["source"], ["report", "source"], ["source", "source"], ["source", "other"]):
        assert lab.dispatch(tmp_path, "bound", memo, dict(memo, refs=refs))["state"] == "incomplete"
    for changed in (dict(memo, payload={"version": True}), dict(memo, key="memo/b")):
        assert lab.dispatch(tmp_path, "bound", memo, changed)["state"] == "binding"
    assert not (tmp_path / "sink").exists()


def test_withdrawal_and_retry(lab, tmp_path):
    a = dict(key="memo/a", refs=["source-a", "report-a"], payload={"case": "a"})
    b = dict(key="memo/b", refs=["source-b", "report-b"], payload={"case": "b"})
    for mode, scenario, expected in [("listed", "omitted", 1), ("bound", "omitted", 0),
                                     ("bound", "receipt", 0), ("bound", "unrelated", 1),
                                     ("host_only", "receipt", 1)]:
        row = lab.trial(tmp_path / mode / scenario, mode, scenario, a, b)
        assert (row["writes"], row["additional"], row["independent"]) == (expected, 0, 1)


def test_denominators(lab):
    from claim_catalog import _percentage
    assert _percentage(["a", "b"], []) is None
    assert _percentage(["a", "b"], [("a", "unchecked")]) is None
    assert _percentage(["a"], [("a", "unchecked"), ("a", "unchecked")]) is None
    assert _percentage(["a"], [("b", "checked")]) is None
    assert _percentage(["a", "b"], [("a", "unchecked"), ("b", "checked")]) == 50


def test_pins_and_inventory(lab, tmp_path):
    from claim_inputs import PINS, read, archive
    for name in PINS:
        (tmp_path / name).write_bytes(b"new edition")
        with pytest.raises(ValueError, match="snapshot drift"):
            read(tmp_path, name)
    row = "100644 blob " + "1" * 40 + "\t"
    good = "a" * 64 + "  part.tar.gz"
    assert archive(row + "s.lean", row + "part.tar.gz", good)["proofs_checked"] == 0
    with pytest.raises(ValueError):
        archive(row + "s.lean", row + "part.tar.gz", good + "\n" + good)
