"""Exercise publication state transitions without any network or shared ledger."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import batch_prep as batch


@pytest.fixture
def github(tmp_path, monkeypatch):
    issues = []
    monkeypatch.setattr(batch, "ROOT", tmp_path)
    monkeypatch.setattr(batch, "STATE_PATH", tmp_path / "state.json")
    monkeypatch.setattr(batch, "now_utc", lambda: "2026-12-01T00:00:00Z")
    monkeypatch.setattr(batch, "fetch_issue", lambda n: dict(number=n, title="example", state="open",
                                                            labels=[], author="reporter"))
    monkeypatch.setattr(sys, "argv", ["batch_prep", "--numbers", "2", "1", "--out", str(tmp_path / "batches")])

    def run(cmd, **kwargs):
        if cmd[2] == "user":
            result = {"login": "owner"}
        elif "POST" in cmd:
            result = dict(json.loads(kwargs["input"]), number=1000 + len(issues), user={"login": "owner"},
                          state="open", html_url="https://example.invalid/batch")
            issues.append(result)
        else:
            page = int(cmd[2].rsplit("=", 1)[1])
            result = issues[100 * (page - 1):100 * page]
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(result))

    monkeypatch.setattr(batch, "_run", run)
    return issues


@pytest.fixture
def remote(github, tmp_path, monkeypatch):
    # Keep real ARK and a disposable checkout. Both exports are outside it.
    root = tmp_path / "checkout"
    for rel in ("bot/record_digest.py", "bot/bundles.py", "kernel/ark.py"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(Path(batch.__file__).resolve().parents[1] / rel, root / rel)
    monkeypatch.setattr(batch, "ROOT", root)
    return github


def test_cold_batch_retry_preserves_locator_and_checks_all_pages(remote, tmp_path, monkeypatch):
    root = batch.ROOT
    legacy = shutil.copytree(root, tmp_path / "legacy")
    remote.extend({"number": n} for n in range(1, 101))
    for code in (1, 3):
        with monkeypatch.context() as failed:
            failed.setattr(subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, code))
            assert batch.main() == code and len(remote) == 100
            assert not batch.STATE_PATH.exists() and not (tmp_path / "batches/latest.json").exists()
    with monkeypatch.context() as first:
        def crash(state):
            raise OSError("state write failed")
        first.setattr(batch, "save_state", crash)
        with pytest.raises(OSError, match="state write failed"):
            batch.main()
    assert len(remote) == 101 and not batch.STATE_PATH.exists()
    original = remote[-1]
    remote[0] = dict(original, number=1, user={"login": "other"})
    # A genuine older card can bind the same bytes to a disposable export.
    old = shutil.copytree(tmp_path / "batches", legacy / "custom")
    subprocess.run([sys.executable, str(legacy / "bot/record_digest.py"),
                    str(next(old.glob("digest-*.json"))), str(legacy / "bot/receipts")], check=True)
    old.rename(legacy / "moved")
    with monkeypatch.context() as retry:
        retry.setattr(batch, "ROOT", legacy)
        with pytest.raises(RuntimeError, match="batch locator"):
            batch.main()
    assert len(remote) == 101 and not batch.STATE_PATH.exists()
    monkeypatch.setattr(batch, "now_utc", lambda: "2026-12-02T00:00:00Z")
    monkeypatch.setattr(sys, "argv", ["batch_prep", "--numbers", "1", "2", "1", "--out", str(tmp_path / "fresh")])
    assert batch.main() == 0
    assert len(remote) == 101
    assert list(batch.load_state()["batches"]) == [str(original["number"])]
    meta = batch.load_state()["batches"][str(original["number"])]
    archived = tmp_path / "fresh" / f"digest-{meta['digest_sha256']}.json"
    assert hashlib.sha256(archived.read_bytes()).hexdigest() == meta["digest_sha256"]
    assert json.loads(archived.read_bytes())["publication"] == {
        "packets": [1, 2], "marker": batch.batch_marker([1, 2]),
        "body_sha256": hashlib.sha256(original["body"].encode()).hexdigest()}
    assert (tmp_path / "fresh/batch-20261201T000000Z.md").read_bytes() == (tmp_path / "batches/latest.md").read_bytes()
    locator = "bot/batches/batch-20261201T000000Z.md"
    assert f"`{locator}`" in original["body"]
    assert (root / locator).read_bytes() == (tmp_path / "fresh/latest.md").read_bytes()
    assert (root / "bot/batches" / archived.name).read_bytes() == archived.read_bytes()
    receipts = root / "bot/receipts"
    graph, = receipts.glob("*/*-ceg.json")
    anchor, = json.loads(graph.read_bytes())["evidence_anchors"]
    assert anchor["locator"] == f"bot/batches/{archived.name}"
    assert (receipts / "latest-batch-card.json").is_file()
    assert not (receipts / "latest-card.json").exists()
    assert batch.main() == 0
    prior_state = batch.STATE_PATH.read_bytes()
    (root / "bot/batches" / archived.name).rename(root / "moved.json")
    with pytest.raises(RuntimeError, match="batch archive"):
        batch.main()
    assert len(remote) == 101 and batch.STATE_PATH.read_bytes() == prior_state


@pytest.mark.parametrize("change", ["duplicate", "edited", "closed", "wrong-author", "missing", "cold-author", "local-edit"])
def test_unresolved_batch_never_creates_another_issue(remote, change):
    assert batch.main() == 0
    if change in {"duplicate", "edited", "closed", "cold-author"}:
        batch.STATE_PATH.unlink()
    if change == "duplicate":
        remote.append(dict(remote[0], number=1001))
    elif change in {"edited", "local-edit"}:
        remote[0]["body"] = remote[0]["body"].replace("example", "updated")
    elif change == "closed":
        remote[0]["state"] = "closed"
    elif change in {"wrong-author", "cold-author"}:
        remote[0]["user"] = {"login": "another"}
    else:
        remote.clear()
    count = len(remote)
    with pytest.raises(RuntimeError, match="batch"):
        batch.main()
    assert len(remote) == count


def test_creation_response_must_match_the_author(remote, monkeypatch):
    run = batch._run

    def altered(cmd, **kw):
        response = run(cmd, **kw)
        if "POST" in cmd:
            response.stdout = json.dumps(dict(remote[-1], user={"login": "another"}))
        return response

    monkeypatch.setattr(batch, "_run", altered)
    with pytest.raises(RuntimeError, match="author"):
        batch.main()
    assert not batch.STATE_PATH.exists()


def test_batch_unknown_result_waits_for_visibility_and_reuses_timestamp(remote, tmp_path, monkeypatch):
    run = batch._run
    writes = []
    def timeout(cmd, **kw):
        response = run(cmd, **kw)
        if "POST" in cmd:
            writes.append(remote.pop())
            raise subprocess.TimeoutExpired(cmd, 90)
        return response

    monkeypatch.setattr(batch, "_run", timeout)
    with pytest.raises(subprocess.TimeoutExpired):
        batch.main()
    monkeypatch.setattr(batch, "now_utc", lambda: "2026-12-02T00:00:00Z")
    with pytest.raises(RuntimeError, match="refusing to resend"):
        batch.main()
    assert len(writes) == 1 and not batch.STATE_PATH.exists()
    remote.extend(writes)
    assert batch.main() == 0
    saved = batch.STATE_PATH.read_bytes()
    assert batch.load_state()["batches"]["1000"]["created_at"] == "2026-12-01T00:00:00Z"
    monkeypatch.setattr(batch, "now_utc", lambda: "2026-12-03T00:00:00Z")
    assert batch.main() == 0
    assert batch.STATE_PATH.read_bytes() == saved
    assert not (tmp_path / "batches/batch-20261203T000000Z.md").exists()
    assert len(writes) == 1

    # An indexed export stays a copy of the preparation, even after a decision
    # and an upstream edit. It must not run ARK or send another POST.
    state = batch.load_state()
    state["processed"]["2"]["status"] = "approved"
    batch.save_state(state)
    saved = batch.STATE_PATH.read_bytes()
    fetch = batch.fetch_issue
    monkeypatch.setattr(batch, "fetch_issue", lambda n: dict(fetch(n), title="changed upstream"))
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail("unexpected ARK registration"))
    source = tmp_path / "batches"
    digest = state["batches"]["1000"]["digest_sha256"]
    names = (f"digest-{digest}.json", "batch-20261201T000000Z.json", "batch-20261201T000000Z.md",
             "latest.json", "latest.md")
    expected = {name: (source / name).read_bytes() for name in names}
    export = tmp_path / "copy"
    monkeypatch.setattr(sys, "argv", ["batch_prep", "--numbers", "1", "2", "--out", str(export)])
    assert batch.main() == 0
    assert {p.name: p.read_bytes() for p in export.glob("*")} == expected
    for ext in ("md", "json"):
        (export / f"latest.{ext}").write_bytes(b"newer")
    assert batch.main() == 0
    assert all((export / f"latest.{ext}").read_bytes() == b"newer" for ext in ("md", "json"))
    (export / "batch-20261201T000000Z.md").write_bytes(b"conflict")
    with pytest.raises(RuntimeError, match="conflicting batch input"):
        batch.main()
    monkeypatch.setattr(sys, "argv", ["batch_prep", "--numbers", "1", "2"])
    assert batch.main() == 0
    assert not list((batch.ROOT / batch.BATCHES_DIR).glob("latest.*"))
    assert batch.STATE_PATH.read_bytes() == saved and len(writes) == len(remote) == 1


def test_filtered_candidates_do_not_define_batch_identity(remote, tmp_path, monkeypatch):
    batch.save_state({})  # The restore step's empty ledger.
    fetch = batch.fetch_issue
    monkeypatch.setattr(batch, "fetch_issue", lambda n: dict(fetch(n), state="closed" if n == 2 else "open"))
    assert batch.main() == 0
    assert batch.load_state()["batches"]["1000"]["packets"] == [1]
    with monkeypatch.context() as changed:
        changed.setattr(sys, "argv", ["batch_prep", "--numbers", "1", "--out", str(tmp_path / "batches")])
        assert batch.main() == 0 and len(remote) == 1
    monkeypatch.setattr(batch, "fetch_issue", fetch)
    monkeypatch.setattr(batch, "now_utc", lambda: "2026-12-02T00:00:00Z")
    assert batch.main() == 0 and len(remote) == 2
    assert batch.load_state()["batches"]["1001"]["packets"] == [1, 2]
    assert set(batch.load_state()["processed"]) == {"1", "2"}
    state = batch.load_state()
    # Retiring #2 leaves two open batches with the same remaining #1.
    state["processed"]["2"]["status"] = "approved"
    batch.save_state(state)
    with pytest.raises(RuntimeError, match="ambiguous"):
        batch.main()
    assert batch.load_state() == state and len(remote) == 2
    state["processed"]["2"]["status"] = "prepared"
    state["processed"]["1"]["status"] = "approved"
    batch.save_state(state)
    assert batch.main() == 0 and len(remote) == 2
    assert batch.load_state() == state

    # A pre-fix marker could bind a two-candidate index to a one-row issue.
    meta = state["batches"]["1001"]
    remote[-1]["body"] = remote[-1]["body"].replace("**2 packet(s)**", "**1 packet(s)**")
    meta["body_sha256"] = hashlib.sha256(remote[-1]["body"].encode()).hexdigest()
    batch.save_state(state)
    with pytest.raises(RuntimeError, match="batch identity"):
        batch.main()
    assert len(remote) == 2


@pytest.mark.parametrize("mode", ["retry", "reopen", "incomplete"])
def test_legacy_batch_checks_actual_table_membership(remote, tmp_path, monkeypatch, mode):
    stamp = "2026-12-01T00:00:00Z"
    packet = batch.assess(batch.fetch_issue(1))
    body = batch.render_issue_body([packet], stamp, "bot/batches/batch-20261201T000000Z.md")
    if mode == "incomplete":
        body = body.replace("**1 packet(s)**", "**2 packet(s)**")
    remote.append(dict(number=6, title="Conversion batch — 2026-12-01", user={"login": "owner"},
                       state="open", body=body))
    batch.save_state({"processed": {"1": {"status": "prepared", "packet": packet}},
                      "batches": {"6": {"created_at": stamp, "open": True, "packets": [1, 2]}}})
    monkeypatch.setattr(batch, "now_utc", lambda: "2026-12-02T00:00:00Z")
    if mode == "incomplete":
        with pytest.raises(RuntimeError, match="legacy batch"):
            batch.main()
        assert len(remote) == 1 and batch.load_state()["batches"]["6"]["packets"] == [1, 2]
        return
    if mode == "retry":
        monkeypatch.setattr(sys, "argv", ["batch_prep", "--numbers", "1", "--out", str(tmp_path / "batches")])
    assert batch.main() == 0
    assert batch.load_state()["batches"]["6"]["packets"] == [1]
    assert len(remote) == 1 + int(mode == "reopen")
    if mode == "reopen":
        assert batch.load_state()["batches"]["1001"]["packets"] == [1, 2]
    else:
        # A cold checkout cannot safely adopt an old unmarked issue or post it again.
        batch.save_state({})
        with pytest.raises(RuntimeError, match="unindexed batch"):
            batch.main()
        assert len(remote) == 1 and batch.load_state() == {}
        # An expanded search still needs to correct the overlapping legacy index.
        batch.save_state({"processed": {}, "batches": {"6": {"created_at": stamp, "packets": [1, 2]}}})
        monkeypatch.setattr(sys, "argv", ["batch_prep", "--numbers", "1", "3", "--out", str(tmp_path / "batches")])
        assert batch.main() == 0 and len(remote) == 2
        assert batch.load_state()["batches"]["6"]["packets"] == [1]
        assert batch.load_state()["batches"]["1001"]["packets"] == [1, 3]
