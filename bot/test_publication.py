"""Exercise publication state transitions without any network or shared ledger."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gate_post as gate


def test_draft_and_failed_post_do_not_produce_delivery_receipts(monkeypatch, tmp_path):
    draft = tmp_path / "draft"
    draft.write_bytes(b"example")
    monkeypatch.setattr(gate, "ROOT", tmp_path)
    def measure(snapshot, *args):
        assert snapshot.read_bytes().startswith(b"example")
        draft.write_bytes(b"changed")
        return {"strict": {"score": 0, "total": 40, "exit": 1, "signal": "0/40"}}, {}
    monkeypatch.setattr(gate, "measure", measure)
    records = []
    def record(snapshot, sha, url, results, provenance):
        assert sha == hashlib.sha256(snapshot.read_bytes()).hexdigest()
        assert results["strict"]["score"] == 0
        records.append(snapshot.read_bytes())
    monkeypatch.setattr(gate, "kernel_record", record)
    monkeypatch.setattr(gate, "publish", lambda *args: "https://github.com/a/r/issues/7")
    args = ["gate_post", str(draft), "--process-map", str(draft), "--repo", "a/r", "--issue", "7"]
    monkeypatch.setattr(sys, "argv", args + ["--draft"])
    assert gate.main() == 0 and records == []
    draft.write_bytes(b"example")
    monkeypatch.setattr(sys, "argv", args + ["--post"])
    with pytest.raises(RuntimeError, match="permalink"):
        gate.main()
    assert records == [gate.publication_body("example", "a/r", "7")[0].encode()]
    assert not (tmp_path / "bot/receipts").exists()


def test_comment_unknown_result_waits_for_exact_confirmation(tmp_path, monkeypatch):
    monkeypatch.setattr(gate, "ROOT", tmp_path)
    body, marker = gate.publication_body("reply", "a/repo", "7")
    visible, writes = [], []
    def api(cmd, **kw):
        if cmd[2] == "user":
            return subprocess.CompletedProcess(cmd, 0, stdout="owner")
        if "POST" in cmd:
            writes.append(json.loads(kw["input"])["body"])
            raise subprocess.TimeoutExpired(cmd, 90)
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(visible))

    monkeypatch.setattr(subprocess, "run", api)
    def publish():
        return gate.publish("a/repo", "7", body, marker)
    with pytest.raises(subprocess.TimeoutExpired):
        publish()
    url = "https://github.com/a/repo/issues/7#issuecomment-91"
    visible.append(dict(id=91, html_url=url, body=body, user={"login": "other"}))
    with pytest.raises(RuntimeError, match="refusing to resend"):
        publish()
    visible[0]["user"]["login"] = "owner"
    assert publish() == url
    visible[0].update(id=92, html_url=url[:-1] + "2")
    with pytest.raises(RuntimeError, match="conflicting remote"):
        publish()
    visible.clear()
    with pytest.raises(RuntimeError, match="refusing to resend"):
        publish()
    assert writes == [body]


def test_concurrent_publisher_reservation(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    monkeypatch.setattr(gate, "ROOT", tmp_path)
    body, marker = gate.publication_body("reply", "a/repo", "7")
    url = "https://github.com/a/repo/issues/7#issuecomment-91"
    readers, writes = Barrier(2), []
    def api(cmd, **kw):
        if cmd[2] == "user":
            return subprocess.CompletedProcess(cmd, 0, stdout="owner")
        if "POST" in cmd:
            writes.append(json.loads(kw["input"])["body"])
            row = dict(id=91, html_url=url, body=body, user={"login": "owner"})
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(row))
        readers.wait(timeout=10)
        return subprocess.CompletedProcess(cmd, 0, stdout="[]")

    monkeypatch.setattr(subprocess, "run", api)
    def send(_):
        try:
            return gate.publish("a/repo", "7", body, marker)
        except RuntimeError as exc:
            assert "refusing to resend" in str(exc)
            return "blocked"
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert set(pool.map(send, range(2))) == {url, "blocked"}
    assert writes == [body]


@pytest.mark.parametrize("control,reply", [(0, 0), (0, 3), (0, 14), (4, 9), (14, 14)])
def test_lp_map_cannot_earn_credit_for_reply(tmp_path, monkeypatch, control, reply):
    kernel = tmp_path / "kernel"
    kernel.mkdir()
    for name in gate.DEPENDENCIES:
        (kernel / name).write_text("pass\n", encoding="utf-8")
    for name in gate.CHECKERS[:2]:
        (kernel / name).write_text(
            'print("40/8 composition — 0/40 mechanisms fired")\nraise SystemExit(1)\n', encoding="utf-8")
    (kernel / "lp-loop-check.py").write_text(
        'import os\nfrom pathlib import Path\n'
        'assert Path(os.environ["ELEPHANT_PROCESS_MAP"]).read_bytes() == b"fixed"\n'
        'body = Path(os.environ["ELEPHANT_REPLY"]).read_bytes()\n'
        'assert body in (b"", b"review") or body.startswith(b"review\\n\\n<!-- elephant-publication:")\n'
        f'n = 14 if b"elephant" in body else {reply} if body else {control}\n'
        'print(f"LP-loop check — {n}/14 edges FIRED")\nraise SystemExit(int(n < 14))\n',
        encoding="utf-8")
    for args in (["init", "-q"], ["add", "kernel"],
                 ["-c", "user.name=test", "-c", "user.email=test@example.invalid", "commit", "-qm", "fixture"]):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True)
    monkeypatch.setattr(gate, "ROOT", tmp_path)
    draft, mapping = tmp_path / "draft", tmp_path / "map"
    draft.write_bytes(b"review")
    mapping.write_bytes(b"fixed")
    scores, provenance = gate.measure(draft, "HEAD", mapping)
    lp = scores["lp-loop-check.py"]
    assert lp["score"] == (None if control else reply)
    assert provenance["lp_empty_reply"]["score"] == control
    assert provenance["lp_empty_reply"]["total"] == 14
    assert lp["total"] == 14 and draft.read_bytes() == b"review"
    if control:
        assert lp["raw"]["score"] == reply and "unavailable" in lp["signal"]
        assert "edges FIRED" not in lp["signal"]
    else:
        assert "edges FIRED" in lp["signal"]

    marked, _ = gate.publication_body("review", "a/repo", "7")
    draft.write_bytes(marked.encode())
    scores, evidence = gate.measure(draft, "HEAD", mapping)
    assert evidence["lp_marked_reply"]["score"] == 14
    assert scores["lp-loop-check.py"] == lp and draft.read_bytes() == marked.encode()
