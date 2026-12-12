"""Offline regression traces: only GitHub I/O is simulated, the ledger is real Git."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

import backlog_watch as bw
from test_bot_gate import _bare, _cmts, _git, _ops_fixture, _workflow, _executable


ENGINE = Path(bw.__file__).resolve().parents[1]
BATCH = "bot/batch-state.json"


def step(root, prefix, *, job="watch", check=True):
    steps = yaml.safe_load((ENGINE / ".github/workflows/backlog-watch.yml").read_text())["jobs"][job]["steps"]
    script = next(s["run"] for s in steps if s.get("name", "").startswith(prefix))
    script = script.replace("/tmp/verify-", "./job-tmp/verify-")
    return _workflow(script, cwd=root, capture_output=True, text=True,
                     env=dict(os.environ, PYTHONPATH=str(ENGINE / "bot")), check=check)


def fresh(origin, root):
    (root / "bot").mkdir(parents=True)
    _git(root, "clone", str(origin), "_ops_state")
    step(root, "Restore state and batch-state")
    return root


@pytest.mark.parametrize("command", ["approve", "packets"])
def test_accepted_post_failed_commit_then_cold_retry(tmp_path, monkeypatch, command):
    origin, seed = _ops_fixture(tmp_path)
    bw.write_json(seed / BATCH, {"batches": {"9": {"packets": [54572]}}})
    bw.write_json(seed / "bot/state.json", {"issue_number": 1, "items": {"54572": {"number": 54572}},
                  "baseline_at": "2026-01-01", "watch_numbers": [54572], "last_digest": "seed"})
    assert bw._commit_ops_state(seed)
    comments = {1: _cmts((11, "c0wb0yp0tat0", "/approve 54572 comment\nreviewed")) if command == "approve" else [],
                9: _cmts((12, "c0wb0yp0tat0", "/packet 54572 hold")) if command == "packets" else []}
    posts = []
    monkeypatch.setattr(bw, "_comments_all", lambda repo, n: list(comments[n]))
    monkeypatch.setattr(bw, "conditional_events", lambda etag, *_: (304, etag, []))
    monkeypatch.setattr(bw, "SEARCHES", [])
    monkeypatch.setattr(bw, "TRACKED", [54572])
    monkeypatch.setattr(bw, "_leg_b_enabled", lambda: (True, "offline"))

    def post(n, body):
        posts.append((n, body))
        if command == "packets":
            comments[n] += _cmts((100 + len(posts), "github-actions[bot]", body))
        if len(posts) == 1:
            hook = bw.ROOT / "_ops_state/.git/hooks/pre-commit"
            _executable(hook, "#!/bin/sh\nexit 1\n")
        return {"id": 100, "url": "offline", "created_at": "2026-01-01T00:00:00Z"}

    monkeypatch.setattr(bw, "post_upstream_comment", post)
    monkeypatch.setattr(bw, "comment_issue", post)
    for attempt in range(2):
        root = fresh(origin, tmp_path / str(attempt))
        monkeypatch.setattr(bw, "ROOT", root)
        monkeypatch.setattr(bw, "REPORTS_DIR", root / "bot/reports")
        rc = bw.main(["--" + command, "--no-issue", "--durable-ops-state", "--state", str(root / "bot/state.json"),
                      "--out", str(root / "bot/outbox")])
        if not rc:
            step(root, "Sync ledger artifacts")
            rc = step(root, "Commit ledger to ops-state", check=False).returncode
        assert bool(rc) == (attempt == 0)
    assert len(posts) == 1, posts
    if command == "approve":
        receipt = json.loads(_bare(origin, "show", "ops-state:bot/receipts/upstream-write-54572-approval-11.json"))
        assert receipt["status"] == "pending"  # ambiguous until reviewed, never resent
    else:
        assert json.loads(_bare(origin, "show", f"ops-state:{BATCH}"))["processed"]["54572"]["status"] == "hold"


@pytest.mark.parametrize("writer", ["workflow", "watcher"])
@pytest.mark.parametrize("local_edit", [False, True])
def test_sync_after_ledger_checkout_advanced(tmp_path, writer, local_edit):
    origin, seed = _ops_fixture(tmp_path)
    assert bw._commit_ops_state(seed)
    root = fresh(origin, tmp_path / "runner")
    step(root, "Sync ledger artifacts")  # first pass, before another writer advances the branch
    newer = {"batches": {"9": {"packets": [54572]}}}
    bw.write_json(seed / BATCH, newer)
    assert bw._commit_ops_state(seed)
    # A pull/rebase advanced the ledger checkout after restore, not the workspace.
    _git(root / "_ops_state", "pull", "--rebase", "origin", "ops-state")
    if local_edit:
        bw.write_json(root / BATCH, {"processed": {"12": {"status": "approved"}}})
    if writer == "watcher":
        success = bw._commit_ops_state(root, retries=1)
    else:
        sync = step(root, "Sync ledger artifacts", check=False)
        success = sync.returncode == 0
        if success:
            step(root, "Commit ledger to ops-state")
    assert success == (not local_edit)  # preserve untouched remote or fail on divergent edits
    assert json.loads(_bare(origin, "show", f"ops-state:{BATCH}")) == newer


@pytest.mark.parametrize("job", ["verify", "watch"])
@pytest.mark.parametrize("case", ["logs", "empty", "copy-error"])
def test_workflow_log_transfer(tmp_path, job, case):
    bot = tmp_path / "bot"
    bot.mkdir()
    temp = tmp_path / "job-tmp"
    temp.mkdir()
    bundle = temp / "verify-bundle"
    if job == "verify":
        # Stand in for the instruments; run the workflow's actual packaging shell.
        (bot / "backlog_watch.py").write_text(
            "import sys\nfrom pathlib import Path\nPath(sys.argv[-1]).write_text('{}')\n")
        source, dest = bot / "receipts", bundle / "logs"
        prefix = "Run read-only verification instruments"
        receipt = bundle / "verify-receipts.json"
    else:
        bundle.mkdir()
        (bundle / "verify-receipts.json").write_text("{}")
        source, dest = bundle / "logs", bot / "receipts"
        prefix = "Stage verify receipts"
        receipt = temp / "verify-receipts.json"
    name = "proto output.log"
    if case != "empty":
        source.mkdir()
        (source / name).write_bytes(b"evidence\r\n")
    if case == "copy-error":
        (dest / name).mkdir(parents=True)  # cp cannot overwrite a directory with a file
    result = step(tmp_path, prefix, job=job, check=False)
    if case == "copy-error":
        assert result.returncode != 0 and name in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert receipt.read_bytes() == b"{}"
        if case == "logs":
            assert (dest / name).read_bytes() == b"evidence\r\n"
        else:
            assert not dest.exists()


@pytest.mark.parametrize("split_remote", [False, True])
def test_workflow_delivers_clean_unpushed_head(tmp_path, split_remote):
    origin, root = _ops_fixture(tmp_path)
    ops = root / "_ops_state"
    step(root, "Sync ledger artifacts")
    _git(ops, "add", "bot")
    _git(ops, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "pending")
    before = _bare(origin, "rev-parse", "ops-state")
    head = _git(ops, "rev-parse", "HEAD")
    assert before != head and not _git(ops, "status", "--porcelain")
    if split_remote:
        # A successful push alone cannot prove the ref at the read URL advanced.
        other = tmp_path / "push.git"
        _git(tmp_path, "clone", "--bare", str(origin), str(other))
        _git(ops, "remote", "set-url", "--push", "origin", str(other))
    result = step(root, "Commit ledger to ops-state", check=False)
    if split_remote:
        assert _bare(other, "rev-parse", "ops-state") == head
        assert result.returncode != 0 and _bare(origin, "rev-parse", "ops-state") == before
    else:
        assert result.returncode == 0, result.stderr
        assert _bare(origin, "rev-parse", "ops-state") == head


@pytest.mark.parametrize("required", [False, True])
def test_batch_without_restore_base(tmp_path, required):
    src = tmp_path / BATCH
    dst = tmp_path / "ledger"
    dst.mkdir()
    target = dst / src.name
    if required:
        with pytest.raises(FileNotFoundError):
            bw.operations.stage_batch_state(tmp_path, dst, required=True)
    else:
        bw.operations.stage_batch_state(tmp_path, dst)
    assert not target.exists()

    bw.write_json(src, {"processed": {"1": {}}})
    bw.operations.stage_batch_state(tmp_path, dst, required=required)  # initialize
    assert target.read_bytes() == src.read_bytes()
    bw.operations.stage_batch_state(tmp_path, dst, required=required)  # identical
    bw.write_json(target, {"processed": {"1": {}, "2": {}}})
    newer = target.read_bytes()
    with pytest.raises(RuntimeError, match="batch-state"):
        bw.operations.stage_batch_state(tmp_path, dst, required=required)
    assert target.read_bytes() == newer


@pytest.mark.parametrize(("fired", "record", "expected"), [
    (None, None, "**not measured**"),
    (0, None, "**0/40 fired**"),
    (40, "measured.md", "**40/40 fired** (`measured.md`)"),
])
def test_card_composition_source(tmp_path, monkeypatch, fired, record, expected):
    monkeypatch.setattr(bw, "ROOT", tmp_path)
    bw.write_json(tmp_path / "bot/receipts/latest-card.json",
                  {"mechanisms": {"fired": fired, "required": 40}, "run_record": record})
    text = bw.render_markdown({"generated_at": "fixture", "changes": [], "item_count": 0})
    assert f"- 40/8 composition: {expected}" in text.splitlines()
