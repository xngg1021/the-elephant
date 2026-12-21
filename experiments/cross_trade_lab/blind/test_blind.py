"""Native controls for the blinded evidence laboratory. No external inputs required."""
import ast
import hashlib
from pathlib import Path
import sys

import pytest

HERE = Path(__file__).resolve().parent


@pytest.fixture
def lab(monkeypatch):
    monkeypatch.syspath_prepend(str(HERE))
    import intervention
    import panel
    import score
    return panel, score, intervention


def test_separate_parsers(lab):
    panel, _, _ = lab
    for role in panel.ROLES:
        code = ast.parse((HERE / (role + ".py")).read_text(encoding="utf8"))
        for item in ast.walk(code):
            if isinstance(item, ast.Import):
                assert all(x.name.split(".")[0] in sys.stdlib_module_names for x in item.names)
            if isinstance(item, ast.ImportFrom):
                assert not item.level and item.module.split(".")[0] in sys.stdlib_module_names
        docs = {"x": dict(kind="research", text="Accuracy: 94%. [Report](notes/file.pdf)"),
                "y": dict(kind="license", text="Use is for non-commercial purposes only.")}
        result = panel.run(role, docs)
        assert "evaluation" in result["x"]["flags"] and result["x"]["refs"] == ["notes/file.pdf"]
        assert "noncommercial" in result["y"]["flags"]


def test_schema_and_seal(lab, tmp_path):
    panel, _, _ = lab
    for invalid in ({"flags": ["data", "data"], "refs": []}, {"flags": ["patent"], "refs": []},
                    {"flags": [], "refs": ["z", "a"]}, {"refs": []}, {"refs": [], "flags": [False]}):
        with pytest.raises(ValueError):
            panel.validate(invalid, "research")
    panel.write(tmp_path / "seal", {})
    with pytest.raises(FileExistsError):
        panel.write(tmp_path / "seal", {"replacement": 1})


def test_overlap_count(lab):
    _, score, _ = lab
    row = dict(flags=["revision"], refs=["r.pdf"])
    a = {"p": row, "q": row}
    b = {"p": row, "q": dict(row, flags=["evaluation"])}
    key = dict.fromkeys(a, {"refs/r.pdf", "flags/limitation", "flags/revision"})
    m = score.summarize(key, a, b, closed=True)
    assert (m["required"], m["both"], m["sender"], m["receiver"], m["missed"]) == (6, 3, 1, 0, 2)
    assert (m["shared_docs"], m["silent_docs"], m["silent_units"], m["extra_receiver"]) == (2, 1, 1, 1)


def test_inventory_denominators(lab):
    _, score, _ = lab
    raw = {"a": {"sha256": "s"}, "b": {"sha256": "s"}, "c": {"sha256": "empty"}}
    a = dict.fromkeys(("a", "b"), {"flags": [], "refs": []})
    counts = score.population(set(raw), raw, a, a)
    assert (counts["rows"], counts["tested"], counts["missing"], counts["distinct"]) == (3, 2, 1, 1)
    from inventory import tree
    assert tree({}) == hashlib.sha1(b"tree 0\0").digest()


def test_withdrawal_arms(lab):
    _, _, gate = lab
    key = {"flags/notice", "flags/patent"}
    data = gate.intervene("doc", {}, {"flags/notice"}, {"flags/notice"}, key)
    assert [v["writes"] for v in data["flags/patent"].values()] == [1, 1, 1, 0]
    assert [v["writes"] for v in data["flags/notice"].values()] == [1, 0, 0, 0]
    assert not any(v["writes"] for v in data["primary"].values())
    assert [v["writes"] for v in data["clean"].values()] == [1, 1, 1, 0]


def test_review_is_external(lab):
    _, _, gate = lab
    result = gate.loss("doc", {"test": 1})
    assert result["two_omit"]["state"] == result["no_record"]["state"] == "review"
    assert result["three_omit"]["writes"] == 1 and result["complete"]["state"] == "withdrawn"
    doc = gate.memo("a", {}, set())
    for incorrect in (None, (), ("a", "a"), ("b",), ("a", "unlisted"), ("a", "")):
        assert gate.trial("minimum", doc, doc, incorrect)["state"] == "review"
    assert gate.trial("minimum", doc, dict(doc, refs=["b"]), ("a",))["state"] == "incomplete"
    assert gate.trial("minimum", doc, dict(doc, payload={}), ("a",))["state"] == "binding"


def test_independent_minimum(lab):
    _, _, gate = lab
    need = {"flags/notice"}
    data = gate.intervene("doc", {}, need, need, need)
    assert [v["writes"] for v in data["flags/notice"].values()] == [1, 0, 0, 0]
    assert all(v["writes"] == 1 for v in data["clean"].values())
    wrong = gate.intervene("doc", {}, set(), need, need)
    assert wrong["clean"]["bound"]["state"] == "incomplete"
