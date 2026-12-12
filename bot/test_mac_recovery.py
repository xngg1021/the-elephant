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
from test_bot_gate import _bare, _cmts, _git, _ops_fixture


ENGINE = Path(bw.__file__).resolve().parents[1]
BATCH = "bot/batch-state.json"


def step(root, prefix, *, check=True):
    steps = yaml.safe_load((ENGINE / ".github/workflows/backlog-watch.yml").read_text())["jobs"]["watch"]["steps"]
    script = next(s["run"] for s in steps if s.get("name", "").startswith(prefix))
    return subprocess.run(["bash", "-e", "-c", script], cwd=root, capture_output=True, text=True,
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
            hook.write_text("#!/bin/sh\nexit 1\n")
            hook.chmod(0o755)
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
