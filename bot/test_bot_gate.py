"""Offline gate tests for the bot loop (no network, no gh, no ark)."""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import backlog_watch as bw  # noqa: E402
import batch_prep as bp  # noqa: E402
import decisions  # noqa: E402
import gate_post  # noqa: E402
import operations  # noqa: E402


@pytest.fixture(autouse=True)
def gate_process_env(monkeypatch, tmp_path_factory):
    # Keep real Git hooks and subprocess output independent of user settings.
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path_factory.getbasetemp() / "empty.gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("PYTHONIOENCODING", "utf-8")


def _executable(path, text):
    # Bash and Git read the shebang as bytes, even on a CRLF checkout.
    path.write_bytes(text.encode("utf-8"))
    path.chmod(0o755)


def _workflow(script, *, cwd, env=None, stubs=None, check=False):
    # Actions runs a script file. Do not pass multiline shell source through
    # Windows command-line quoting, or inject native paths into that source.
    env = {**os.environ, **(env or {})}
    if stubs is not None:
        env["PATH"] = os.pathsep.join((str(stubs), env["PATH"]))
        # Git Bash can prepend its own curl.exe before user-supplied PATH.
        # Bind fixtures at the shell boundary so this never contacts a live endpoint.
        env["FIXTURE_BIN"] = Path(os.path.relpath(stubs, cwd)).as_posix()
        for name in ("curl", "gh", "pip", "python3"):
            if (stubs / name).is_file():
                script = f'{name}() {{ "$BASH" "$FIXTURE_BIN/{name}" "$@"; }}\n' + script
    with tempfile.TemporaryDirectory() as temp:
        step = Path(temp) / "step.sh"
        step.write_bytes(script.encode("utf-8"))
        shell = env["GIT_BASH_EXE"] if os.name == "nt" else "bash"
        return subprocess.run([shell, "-e", step.as_posix()], cwd=cwd, env=env, check=check, capture_output=True, text=True)


def _run_main(args):
    old = sys.argv
    sys.argv = args
    try:
        return bw.main()
    finally:
        sys.argv = old


def _cmts(*pairs):
    return [{"id": cid, "user": {"login": user}, "body": body} for cid, user, body in pairs]


def _publisher_repo(tmp_path):
    repo = tmp_path / "engine"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    kernel = repo / "kernel"
    kernel.mkdir()
    (kernel / "map_40_8.py").write_text("VALUE = 1\n")
    (kernel / "check-40-8-map.py").write_text("from map_40_8 import VALUE\nassert VALUE == 1\n")
    for name in gate_post.CHECKERS:
        header = "LP-loop check — 3/14 edges FIRED" if name == "lp-loop-check.py" else "40/8 composition — 2/40 mechanisms fired"
        (kernel / name).write_text(f"import sys\nfrom map_40_8 import VALUE\nprint({header!r})\nsys.exit(1)\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "kernel"], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=test", "-c",
                    "user.email=test@example.invalid", "commit", "-qm", "checkers"], check=True)
    return repo


def test_publisher_does_not_record_or_post_when_checkers_are_missing(monkeypatch, tmp_path):
    draft = tmp_path / "draft.md"
    draft.write_text("A short draft.\n", encoding="utf-8")
    repo = _publisher_repo(tmp_path)
    subprocess.run(["git", "-C", str(repo), "rm", "-q", "kernel/map_40_8.py"], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=test", "-c",
                    "user.email=test@example.invalid", "commit", "-qm", "missing map"], check=True)
    monkeypatch.setattr(gate_post, "ROOT", repo)
    calls = []
    monkeypatch.setattr(gate_post, "kernel_record", lambda *args: calls.append("record"))
    real_run = subprocess.run
    def safe_run(command, *args, **kwargs):
        assert command[0] != "gh", "test must never call GitHub"
        return real_run(command, *args, **kwargs)
    monkeypatch.setattr(gate_post.subprocess, "run", safe_run)
    monkeypatch.setattr(sys, "argv", ["gate_post", str(draft), "--process-map", str(draft), "--repo", "sample/project", "--issue", "1",
                                     "--ops-ref", "HEAD", "--post"])
    with pytest.raises((RuntimeError, subprocess.CalledProcessError)):
        gate_post.main()
    assert calls == []


def test_publisher_rejects_failed_checker_output(monkeypatch, tmp_path):
    repo = _publisher_repo(tmp_path)
    (repo / "kernel" / gate_post.CHECKERS[0]).write_text('import sys\nprint("measurement unavailable")\nsys.exit(1)\n')
    subprocess.run(["git", "-C", str(repo), "add", "kernel"], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=test", "-c",
                    "user.email=test@example.invalid", "commit", "-qm", "bad output"], check=True)
    monkeypatch.setattr(gate_post, "ROOT", repo)
    draft = tmp_path / "draft.md"
    draft.write_text("A short draft.\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="invalid measurement"):
        gate_post.measure(draft, "HEAD", draft)


def test_publisher_accepts_honest_partial_measurements(monkeypatch, tmp_path):
    repo = _publisher_repo(tmp_path)
    monkeypatch.setattr(gate_post, "ROOT", repo)
    draft = tmp_path / "draft.md"
    draft.write_text("A short draft.\n", encoding="utf-8")
    measurements, provenance = gate_post.measure(draft, "HEAD", draft)
    assert all(value["exit"] == 1 for value in measurements.values())
    assert provenance["ops_commit"] == subprocess.check_output(
        ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    assert set(provenance["inputs"]) == set(gate_post.CHECKERS) | {
        "map_40_8.py", "check-40-8-map.py", "process-map.md"}


def test_publisher_rejects_drifted_map(monkeypatch, tmp_path):
    repo = _publisher_repo(tmp_path)
    (repo / "kernel" / "map_40_8.py").write_text("VALUE = 2\n")
    subprocess.run(["git", "-C", str(repo), "add", "kernel"], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=test", "-c",
                    "user.email=test@example.invalid", "commit", "-qm", "map drift"], check=True)
    monkeypatch.setattr(gate_post, "ROOT", repo)
    draft = tmp_path / "draft.md"
    draft.write_text("draft")
    with pytest.raises(RuntimeError, match="map"):
        gate_post.measure(draft, "HEAD", draft)


def test_publisher_uses_one_commit_when_ref_moves(monkeypatch, tmp_path):
    repo = _publisher_repo(tmp_path)
    old = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    subprocess.run(["git", "-C", str(repo), "branch", "moving", old], check=True)
    (repo / "kernel" / "map_40_8.py").write_text("VALUE = 2\n")
    subprocess.run(["git", "-C", str(repo), "add", "kernel"], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=test", "-c",
                    "user.email=test@example.invalid", "commit", "-qm", "next"], check=True)
    monkeypatch.setattr(gate_post, "ROOT", repo)
    real_run = subprocess.run
    reads = []
    def move_ref(command, *args, **kwargs):
        if command[:4] == ["git", "-C", str(repo), "show"]:
            reads.append(command[-1])
            if len(reads) == 1:
                real_run(["git", "-C", str(repo), "branch", "-f", "moving", "HEAD"], check=True)
        return real_run(command, *args, **kwargs)
    monkeypatch.setattr(gate_post.subprocess, "run", move_ref)
    draft = tmp_path / "draft.md"
    draft.write_text("draft")
    results, provenance = gate_post.measure(draft, "moving", draft)
    assert provenance["ops_commit"] == old
    assert all(item.startswith(old + ":kernel/") for item in reads)
    assert len(reads) == len(gate_post.CHECKERS) + len(gate_post.DEPENDENCIES)
    assert all(value["exit"] == 1 for value in results.values())


def test_publisher_freezes_source_bytes_for_measurement_and_record(monkeypatch, tmp_path):
    draft = tmp_path / "draft.md"
    draft.write_bytes(b"original\n")
    seen = {}
    def measure(snapshot, ref, process_map):
        draft.write_bytes(b"changed\n")
        seen["measured"] = snapshot.read_bytes()
        return {}, {"ops_commit": "test", "inputs": {}}
    def record(snapshot, sha, url, measurements, provenance):
        seen["recorded"] = snapshot.read_bytes()
        seen["sha"] = sha
    monkeypatch.setattr(gate_post, "measure", measure)
    monkeypatch.setattr(gate_post, "kernel_record", record)
    url = "https://github.com/sample/project/issues/1#issuecomment-7"
    monkeypatch.setattr(gate_post, "publish", lambda *args: url)
    monkeypatch.setattr(gate_post, "publication_receipt", lambda *args: None)
    monkeypatch.setattr(sys, "argv", ["gate_post", str(draft), "--process-map", str(draft), "--repo", "sample/project", "--issue", "1", "--post"])
    assert gate_post.main() == 0
    expected = gate_post.publication_body("original\n", "sample/project", "1")[0].encode()
    assert seen["measured"] == seen["recorded"] == expected
    assert seen["sha"] == hashlib.sha256(expected).hexdigest()


def test_publisher_ledger_ids_include_repository_and_reject_legacy_collision(monkeypatch, tmp_path):
    root = tmp_path / "engine"
    (root / "bot").mkdir(parents=True)
    monkeypatch.setattr(gate_post, "ROOT", root)
    # Observe the real bundles: the exporter validates their final bytes, so a
    # subprocess double returning exit 0 without writing files is insufficient.
    draft = tmp_path / "draft"
    draft.write_bytes(b"same")
    sha = hashlib.sha256(draft.read_bytes()).hexdigest()
    for repo in ("a/one", "b/two"):
        gate_post.kernel_record(draft, sha, f"https://github.com/{repo}/issues/7", {}, {})
    dirs = list((root / "bot" / "receipts").iterdir())
    assert len(dirs) == 2
    assert all(len(list(d.glob("*.json"))) == 4 for d in dirs)
    from kernel.ark import validate_pair
    for directory in dirs:
        graph, = directory.glob("*-ceg.json")
        ledger, = directory.glob("*-decisions.json")
        validate_pair(graph, ledger)
    with sqlite3.connect(root / "bot" / "ledger.db") as db:
        assert db.execute("SELECT COUNT(*), COUNT(DISTINCT artifact_id) FROM artifacts").fetchone() == (2, 2)
    legacy = tmp_path / "legacy"
    (legacy / "bot").mkdir(parents=True)
    monkeypatch.setattr(gate_post, "ROOT", legacy)
    with sqlite3.connect(legacy / "bot" / "ledger.db") as db:
        db.execute("CREATE TABLE artifacts (artifact_id TEXT PRIMARY KEY)")
        db.execute("INSERT INTO artifacts VALUES (?)", (f"comment-{sha[:12]}-i7",))
    with pytest.raises(RuntimeError, match="legacy"):
        gate_post.kernel_record(tmp_path / "draft", sha, "https://github.com/a/one/issues/7", {}, {})
    assert not list((legacy / "bot" / "receipts").iterdir())


def test_publisher_recovers_lost_response_and_ignores_forged_marker(monkeypatch, tmp_path):
    monkeypatch.setattr(gate_post, "ROOT", tmp_path)
    body, marker = gate_post.publication_body("draft\n", "a/repo", "7")
    comments = [{"id": 10, "user": {"login": "untrusted"}, "body": body}]
    posts = []
    def run(command, **kwargs):
        if command[0:3] == ["gh", "api", "user"]:
            return subprocess.CompletedProcess(command, 0, stdout="owner\n", stderr="")
        if "--input" in command:
            sent = json.loads(kwargs["input"])["body"]
            posts.append(sent)
            comments.append({"id": 11, "user": {"login": "owner"}, "body": sent,
                             "html_url": "https://github.com/a/repo/issues/7#issuecomment-11"})
            raise subprocess.CalledProcessError(1, command, stderr="response lost")
        return subprocess.CompletedProcess(command, 0, stdout=json.dumps(comments), stderr="")
    monkeypatch.setattr(gate_post.subprocess, "run", run)
    with pytest.raises(subprocess.CalledProcessError):
        gate_post.publish("a/repo", "7", body, marker)
    assert gate_post.publish("a/repo", "7", body, marker).endswith("issuecomment-11")
    assert posts == [body]


@pytest.mark.parametrize("duplicate", [False, True])
def test_publisher_refuses_conflicting_trusted_marker(monkeypatch, duplicate):
    body, marker = gate_post.publication_body("draft", "a/repo", "7")
    comments = [{"id": 10, "user": {"login": "owner"}, "body": body if duplicate else "different\n" + marker}]
    if duplicate:
        comments.append({"id": 11, "user": {"login": "owner"}, "body": body})
    def run(command, **kwargs):
        assert "--input" not in command
        text = "owner\n" if command[0:3] == ["gh", "api", "user"] else json.dumps(comments)
        return subprocess.CompletedProcess(command, 0, stdout=text, stderr="")
    monkeypatch.setattr(gate_post.subprocess, "run", run)
    with pytest.raises(RuntimeError, match="conflicting"):
        gate_post.publish("a/repo", "7", body, marker)


def test_publisher_measures_the_exact_marked_publication(monkeypatch, tmp_path):
    root = tmp_path / "engine"
    root.mkdir()
    monkeypatch.setattr(gate_post, "ROOT", root)
    draft = tmp_path / "draft"
    draft.write_text("draft\n")
    seen = {}
    def measure(snapshot, ref, process_map):
        seen["measured"] = snapshot.read_bytes()
        return {}, {"ops_commit": "test", "inputs": {}}
    def record(snapshot, sha, url, measurements, provenance):
        seen["recorded"] = (snapshot.read_bytes(), sha)
    def publish(repo, issue, body, marker):
        seen["published"] = body.encode()
        assert marker in body
        return f"https://github.com/{repo}/issues/{issue}#issuecomment-1"
    monkeypatch.setattr(gate_post, "measure", measure)
    monkeypatch.setattr(gate_post, "kernel_record", record)
    monkeypatch.setattr(gate_post, "publish", publish)
    monkeypatch.setattr(sys, "argv", ["gate_post", str(draft), "--process-map", str(draft), "--repo", "A/Repo", "--issue", "7", "--post"])
    assert gate_post.main() == 0
    assert seen["measured"] == seen["recorded"][0] == seen["published"]
    assert seen["recorded"][1] == hashlib.sha256(seen["published"]).hexdigest()
    receipt = json.loads(next((root / "bot" / "receipts").glob("publication-*.json")).read_text())
    assert receipt["body_sha256"] == seen["recorded"][1]
    assert receipt["url"] == "https://github.com/a/repo/issues/7#issuecomment-1"


def test_publisher_completed_record_can_be_reused_but_partial_or_changed_cannot(tmp_path):
    db = tmp_path / "ledger.db"
    with sqlite3.connect(db) as conn:
        conn.executescript("CREATE TABLE artifacts (artifact_id TEXT, kind TEXT, payload_json TEXT, payload_sha256 TEXT);"
                           "CREATE TABLE claim_evidence (claim_id TEXT, artifact_id TEXT, stance TEXT, locator TEXT);"
                           "CREATE TABLE decisions (decision_id TEXT, artifact_id TEXT, verdict TEXT);"
                           "CREATE TABLE decision_events (seq INTEGER, decision_id TEXT, new_state TEXT, verdict_override TEXT);"
                           "CREATE TABLE decision_corrections (decision_id TEXT);")
        raw = '{"body": "same"}'
        conn.execute("INSERT INTO artifacts VALUES (?, ?, ?, ?)",
                     ("a", "computation_artifact", raw, hashlib.sha256(raw.encode()).hexdigest()))
        conn.execute("INSERT INTO claim_evidence VALUES (?, ?, ?, ?)", ("c", "a", "supports", "https://github.com/a/r/issues/7"))
        conn.execute("INSERT INTO decisions VALUES (?, ?, ?)", ("d", "a", "positive"))
        conn.execute("INSERT INTO decision_events VALUES (?, ?, ?, ?)", (1, "d", "active", None))
    url = "https://github.com/a/r/issues/7"
    assert gate_post.completed_record(db, "a", "c", "d", {"body": "same"}, url)
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE artifacts SET kind = 'other'")
    with pytest.raises(RuntimeError, match="integrity"):
        gate_post.completed_record(db, "a", "c", "d", {"body": "same"}, url)
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE artifacts SET kind = 'computation_artifact', payload_sha256 = 'bad'")
    with pytest.raises(RuntimeError, match="integrity"):
        gate_post.completed_record(db, "a", "c", "d", {"body": "same"}, url)
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE artifacts SET payload_sha256 = ?", (hashlib.sha256(raw.encode()).hexdigest(),))
    with pytest.raises(RuntimeError, match="mismatch"):
        gate_post.completed_record(db, "a", "c", "d", {"body": "changed"}, url)
    with pytest.raises(RuntimeError, match="incomplete"):
        gate_post.completed_record(db, "a", "c", "d", {"body": "same"}, "https://github.com/other/r/issues/7")
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO decision_events VALUES (?, ?, ?, ?)", (2, "d", "pruned", None))
    with pytest.raises(RuntimeError, match="incomplete"):
        gate_post.completed_record(db, "a", "c", "d", {"body": "same"}, url)
    with sqlite3.connect(db) as conn:
        conn.execute("DELETE FROM decision_events WHERE seq = 2")
        conn.execute("INSERT INTO decision_corrections VALUES (?)", ("d",))
    with pytest.raises(RuntimeError, match="incomplete"):
        gate_post.completed_record(db, "a", "c", "d", {"body": "same"}, url)


def test_pin_generator_preserves_existing_history(tmp_path):
    root = Path(__file__).resolve().parents[1]
    kernel = tmp_path / "kernel"
    kernel.mkdir()
    (kernel / "run.sh").write_bytes((root / "kernel" / "run.sh").read_bytes().replace(b"\r\n", b"\n"))
    folder = tmp_path / 'checks/pins'
    folder.mkdir(parents=True)
    shutil.copyfile(root / 'checks/pins.py', tmp_path / 'checks/pins.py')
    sheet = folder / 'release.sha256'
    sheet.write_bytes(b'-  kernel/run.sh\n')
    sentinels = [kernel / "elephant-ledger.db", kernel / "elephant-ceg.json",
                 kernel / "elephant-decisions.json"]
    for path in sentinels:
        path.write_bytes(b"existing history")
    subprocess.run(["sh", "kernel/run.sh"], cwd=tmp_path, check=True, capture_output=True)
    assert all(path.read_bytes() == b"existing history" for path in sentinels)
    assert sheet.read_bytes() == hashlib.sha256((kernel / 'run.sh').read_bytes()).hexdigest().encode() + b'  kernel/run.sh\n'


def test_historical_rebuild_refuses_existing_output(tmp_path):
    script = Path(__file__).resolve().parents[1] / "kernel" / "historical.sh"
    existing = tmp_path / "existing"
    existing.mkdir()
    sentinel = existing / "elephant-ledger.db"
    sentinel.write_bytes(b"preserve")
    local = tmp_path / "historical.sh"
    local.write_bytes(script.read_bytes().replace(b"\r\n", b"\n"))
    result = subprocess.run(["sh", local.name, existing.name], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode != 0
    assert "must not already exist" in result.stderr
    assert sentinel.read_bytes() == b"preserve"


def _setup_offline_main(
    monkeypatch,
    tmp_path: Path,
    *,
    gate_comments: list[dict] | None = None,
    batch_comments: dict[int, list[dict]] | None = None,
    batch_state: dict | None = None,
    state_data: dict | None = None,
):
    """Wire backlog_watch.main() to run completely offline inside tmp_path."""
    repo_root = tmp_path / "repo"
    (repo_root / "bot" / "receipts").mkdir(parents=True)
    (repo_root / "bot" / "outbox").mkdir(parents=True)
    (repo_root / "bot" / "reports").mkdir(parents=True)
    batch_state_path = repo_root / "bot" / "batch-state.json"
    if batch_state is not None:
        batch_state_path.write_text(json.dumps(batch_state, indent=2), encoding="utf-8")

    state_path = tmp_path / "state.json"
    base_state = {
        "baseline_at": "2026-12-06",
        "etag": '"etag-1"',
        "issue_number": 1,
        "items": {"54572": {
            "number": 54572, "title": "t", "state": "open", "labels": [],
            "updated_at": "2026-12-06T00:00:00Z", "comments": 0,
            "last_comment_id": None, "last_comment_user": None,
            "last_comment_at": None, "last_comment_preview": "",
        }},
        "watch_numbers": [54572],
        "seen_event_ids": [],
    }
    if state_data is not None:
        base_state.update(state_data)
    state_path.write_text(json.dumps(base_state, indent=2), encoding="utf-8")

    monkeypatch.setattr(bw, "ROOT", repo_root)
    monkeypatch.setattr(bw, "REPORTS_DIR", repo_root / "bot" / "reports")
    monkeypatch.setattr(bw, "TRACKED", [54572])
    monkeypatch.setattr(bw, "SEARCHES", [])
    monkeypatch.setattr(bw, "snapshot_issue", lambda n: dict(base_state["items"][str(n)]))
    monkeypatch.setattr(bw, "search_numbers", lambda q, cursor=None: [])
    monkeypatch.setattr(bw, "conditional_events", lambda etag, *_: (304, etag, []))
    monkeypatch.setattr(bw, "posted_change_fingerprints", lambda n: set())
    monkeypatch.setattr(bw, "posted_event_ids", lambda n: set())  # offline: no network reads of the watch issue

    gate_cmts = gate_comments or []
    batch_cmts = batch_comments or {}

    def fake_comments_all(repo: str, number: int) -> list[dict]:
        assert repo == bw.PRIVATE_REPO
        if number == 1:
            return list(gate_cmts)
        return list(batch_cmts.get(number, []))

    monkeypatch.setattr(bw, "_comments_all", fake_comments_all)

    posted_private: list[tuple[int, str]] = []
    monkeypatch.setattr(bw, "comment_issue", lambda num, body: posted_private.append((num, body)))

    return {
        "root": repo_root,
        "state_path": state_path,
        "batch_state_path": batch_state_path,
        "receipts_dir": repo_root / "bot" / "receipts",
        "posted_private": posted_private,
    }


def test_record_digest_card_failure_warns_but_still_posts(monkeypatch, tmp_path, capsys):
    """warn-not-block: record_digest exit 1 (card-level) warns; exit !=0,1 (operational) raises."""
    env = _setup_offline_main(monkeypatch, tmp_path)
    fresh = json.loads(env["state_path"].read_text())["items"]["54572"]
    fresh["state"] = "closed"
    monkeypatch.setattr(bw, "snapshot_issue", lambda number: dict(fresh))
    monkeypatch.setattr(bw, "conditional_events", lambda etag, *_: (200, '"e2"', [
        {"id": "ev-1", "type": "IssuesEvent",
         "payload": {"action": "closed", "issue": {"number": 54572, "title": "t"}}},
    ]))
    # The marker check reads the watch issue's real tail; keep the test hermetic.
    monkeypatch.setattr(bw, "_newest_bot_post", lambda number: "")
    real_run = bw.subprocess.run
    mode = {"rc": 1}

    def fake_run(cmd, **kwargs):
        if "record_digest.py" in str(cmd):
            rc = mode["rc"]
            out = subprocess.CompletedProcess(cmd, rc, "card invalid" if rc == 1 else "", "ark boom" if rc == 3 else "")
            if kwargs.get("check") and rc:
                raise subprocess.CalledProcessError(rc, cmd)
            return out
        return real_run(cmd, **kwargs)

    monkeypatch.setattr(bw.subprocess, "run", fake_run)
    args = ["backlog_watch.py", "--state", str(env["state_path"]), "--out",
            str(env["root"] / "bot" / "outbox"), "--record"]
    assert _run_main(args) == 0
    assert len(env["posted_private"]) == 1, "card-level record failure must not block the digest post"
    assert "posting digest anyway" in capsys.readouterr().err
    mode["rc"] = 3
    fresh["state"] = "open"
    monkeypatch.setattr(bw, "conditional_events", lambda etag, *_: (200, '"e3"', [
        {"id": "ev-2", "type": "IssuesEvent",
         "payload": {"action": "reopened", "issue": {"number": 54572, "title": "t"}}},
    ]))
    with pytest.raises(RuntimeError, match="operationally"):
        _run_main(args)


def test_events_retention_gap_detected_on_short_stream(monkeypatch):
    """Raw signal: zero overlap with seen ids is flagged at any stream length.

    The continuity interpretation (quiet-repo expiry vs polling outage) lives in
    main(); this pins only the raw detector.
    """
    def api(cmd, **kwargs):
        rows = [{"id": f"new-{i}", "type": "WatchEvent"} for i in range(40)]
        return subprocess.CompletedProcess(cmd, 0, 'HTTP/2 200 OK\nETag: "e"\n\n' + json.dumps(rows), "")

    monkeypatch.setattr(bw.subprocess, "run", api)
    status, etag, batch = bw.conditional_events(None, {"ancient-1", "ancient-2"})
    assert status == 200 and batch.retention_gap is True and batch.pages == 1
    # Fresh state (nothing seen before) never reports a gap.
    status, etag, batch = bw.conditional_events(None, set())
    assert batch.retention_gap is False


def test_short_stream_gap_suppressed_by_poll_continuity_and_fires_after_outage(monkeypatch, tmp_path):
    """Zero-overlap on a short stream: quiet repo + fresh polls = no gap; stale polls = gap."""
    poll = bw.conditional_events
    import datetime as dt
    rows = [{"id": "new-1", "type": "IssuesEvent",
             "payload": {"action": "closed", "issue": {"number": 54572, "title": "t"}}}]

    today = dt.datetime.now(dt.timezone.utc).date().isoformat()
    for n, (last_poll, expect_gap) in enumerate(((today, False), ("2020-01-01", True), (None, True))):
        env = _setup_offline_main(monkeypatch, tmp_path / f"case{n}", state_data={
            "seen_event_ids": ["ancient-1"],
            **({"last_event_poll_day": last_poll} if last_poll else {}),
        })
        monkeypatch.setattr(bw, "conditional_events", poll)

        def api(cmd, **kwargs):
            return subprocess.CompletedProcess(cmd, 0, 'HTTP/2 200 OK\nETag: "e"\n\n' + json.dumps(rows), "")

        monkeypatch.setattr(bw.subprocess, "run", api)
        fresh = json.loads(env["state_path"].read_text())["items"]["54572"]
        fresh["state"] = "closed"
        monkeypatch.setattr(bw, "snapshot_issue", lambda number: dict(fresh))
        monkeypatch.setattr(bw, "_newest_bot_post", lambda number: "")
        out = env["root"] / "bot" / "outbox"
        assert bw.main(["--state", str(env["state_path"]), "--out", str(out), "--no-issue"]) == 0
        digest = json.loads((out / "latest.json").read_text())
        gap_changes = [c for c in digest["changes"] if c["type"] == "event_gap"]
        assert bool(gap_changes) is expect_gap, f"last_poll={last_poll}"
        # The continuity token is persisted on every successful poll.
        assert json.loads(env["state_path"].read_text())["last_event_poll_day"] == today


def test_record_digest_operational_failures_exit_3(tmp_path):
    import subprocess as sp
    script = Path(bw.ROOT) / "bot" / "record_digest.py"
    # Missing digest file: operational, not card-level.
    out = sp.run([sys.executable, str(script), str(tmp_path / "nope.json"), str(tmp_path / "receipts")],
                 capture_output=True, text=True)
    assert out.returncode == 3 and "operational failure" in out.stderr
    # Unwritable receipts dir: card write fails operationally.
    digest = tmp_path / "d.json"
    digest.write_text(json.dumps({"changes": [], "item_count": 0}))
    blocked = tmp_path / "blocked"
    blocked.write_text("not a dir")
    out = sp.run([sys.executable, str(script), str(digest), str(blocked / "receipts")],
                 capture_output=True, text=True)
    assert out.returncode == 3 and "operational failure" in out.stderr


def test_watch_job_stages_verify_logs_for_durable_sync():
    import re as _re
    import shlex
    import yaml
    doc = yaml.safe_load((Path(bw.ROOT) / ".github" / "workflows" / "backlog-watch.yml").read_text(encoding="utf-8"))
    allowed_exprs = ("${{ github.ref }}", "${{ github.run_id }}", "${{ github.workspace }}", "${{ secrets.GITHUB_TOKEN }}")
    def _check_exprs(text, label):
        for m in _re.finditer(r"\$\{\{.*?\}\}", text, _re.DOTALL):
            assert m.group(0) in allowed_exprs, f"{label} has an unallowed Actions expression: {m.group(0)[:60]}"
    assert set(doc["jobs"].keys()) == {"verify", "watch"}, f"job set drifted: {set(doc['jobs'].keys())}"
    wf_env = {k: str(v) for k, v in (doc.get("env") or {}).items()}
    job_envs = {j: {k: str(v) for k, v in (doc["jobs"][j].get("env") or {}).items()} for j in ("verify", "watch")}
    step_envs = {}
    for job_name in ("verify", "watch"):
        for s in doc["jobs"][job_name]["steps"]:
            if s.get("name"):
                step_envs[(job_name, s["name"])] = {k: str(v) for k, v in (s.get("env") or {}).items()}
    def _env_ctx_for(job_name, step_name):
        return {**wf_env, **job_envs[job_name], **step_envs.get((job_name, step_name), {})}
    steps = doc["jobs"]["watch"]["steps"]
    stage = next(s for s in steps if s.get("name") == "Stage verify receipts")
    sync = next(s for s in steps if s.get("name") == "Sync ledger artifacts into the ops-state checkout")
    # The workflow must call the single implementation, not re-implement the logic.
    assert "stage_verify_logs" in stage["run"]
    assert "sync_ledger_artifacts" in sync["run"]
    # The artifact boundary is pinned: the upload and download must carry the
    # whole bundle (receipts + logs) under the SAME artifact name, or the chain
    # breaks with only warnings.
    upload = next(s for s in doc["jobs"]["verify"]["steps"] if s.get("name") == "Upload verify receipts")
    assert upload.get("with", {}).get("path") == "/tmp/verify-bundle", f"upload path drifted: {upload.get('with', {}).get('path')}"
    assert upload.get("with", {}).get("name") == "verify-receipts", f"upload name drifted: {upload.get('with', {}).get('name')}"
    download = next(s for s in steps if s.get("name") == "Download verify receipts")
    assert download.get("with", {}).get("path") == "/tmp/verify-bundle", f"download path drifted: {download.get('with', {}).get('path')}"
    assert download.get("with", {}).get("name") == "verify-receipts", f"download name drifted: {download.get('with', {}).get('name')}"
    # The guard is a property over the WHOLE chain, not a closed name set: every
    # run step in both jobs must be free of swallowed commands and ad-hoc copy
    # sites, with the named exceptions (the restore's single shutil copy to
    # bot/receipts, the commit's rebase-abort cleanup, the WasmEdge install's
    # cp -a into $HOME/.wasmedge).
    watch = next(s for s in steps if s.get("name") == "Watch backlog and repo-local packets")
    assert "--state bot/state.json" in watch["run"], f"watch step state identity drifted: {watch['run'][:120]}"
    restore = next(s for s in steps if s.get("name") == "Restore state and batch-state from the ops-state ledger")
    commit = next(s for s in steps if s.get("name") == "Commit ledger to ops-state (main stays clean)")
    all_run_steps = []
    for job_name in ("verify", "watch"):
        # No defaults.run overrides at workflow or job level: a shell override
        # removes -e/pipefail from every run step in the job.
        wf_defaults = (doc.get("defaults") or {}).get("run") or {}
        assert "shell" not in wf_defaults and "working-directory" not in wf_defaults, f"workflow defaults.run overrides: {wf_defaults}"
        job_defaults = (doc["jobs"][job_name].get("defaults") or {}).get("run") or {}
        assert "shell" not in job_defaults and "working-directory" not in job_defaults, f"{job_name} defaults.run overrides: {job_defaults}"
        for s in doc["jobs"][job_name]["steps"]:
            assert "working-directory" not in s, f"{job_name} step {s.get('name', '')} overrides the working directory"
            if "run" in s:
                assert "shell" not in s, f"{job_name} step {s.get('name', '')} overrides the shell"
                all_run_steps.append((job_name, s.get("name", ""), s["run"]))
    # The evidence-reference property: every line in every run step that mentions
    # an evidence path (bot/receipts, /tmp/verify-bundle, _ops_state/bot/receipts)
    # must be one of the known-good pinned lines — no dd/tee/cat>/tar/curl -o
    # copy can hide in a line the pins do not already cover exactly.
    evidence_paths = ("bot/receipts", "/tmp/verify-bundle", "/tmp/verify-receipts.json", "_ops_state/bot/receipts", "bot/state.json", "bot/batch-state.json", "_ops_state/bot/state.json", "bot/outbox", "bot/reports", "bot/batches")
    known_good = {
        "Run read-only verification instruments": ["python3 bot/backlog_watch.py --verify-only --receipts-file /tmp/verify-receipts.json"],
        "Stage verify bundle": ["python3 -c \"import pathlib, sys; sys.path.insert(0, 'bot'); import backlog_watch as bw; bw.stage_verify_bundle(pathlib.Path('/tmp/verify-receipts.json'), pathlib.Path('/tmp/verify-bundle'), pathlib.Path('bot/receipts'))\""],
        "Restore state and batch-state from the ops-state ledger": ["receipts = pathlib.Path(\"_ops_state/bot/receipts\")", "shutil.copytree(receipts, pathlib.Path(\"bot/receipts\"), dirs_exist_ok=True)"],
        "Stage verify receipts": ["python3 -c \"import pathlib, sys; sys.path.insert(0, 'bot'); import backlog_watch as bw; bw.stage_verify_logs(pathlib.Path('/tmp/verify-bundle'), pathlib.Path('bot/receipts'), pathlib.Path('/tmp/verify-receipts.json'))\""],
        "Watch backlog and repo-local packets": ["python3 bot/backlog_watch.py --state bot/state.json --receipts-file /tmp/verify-receipts.json --record --packets --durable-ops-state"],
        "Summarize verification instruments": ["python3 - \"$RECEIPTS_FILE\" <<'PY'"],
        "Sync ledger artifacts into the ops-state checkout": ["bw.load_committed_approval_ids(pathlib.Path(\"bot/receipts\"), strict=True)", "bw.sync_ledger_artifacts(pathlib.Path(\".\"), pathlib.Path(\"_ops_state/bot\"), pathlib.Path(\"bot/state.json\"))"],
    }
    def _unescape(s):
        """Decode printf/echo -e escape sequences so opaque payloads resolve
        to their verbs (\\x72\\x6d -> rm, \\u0072 -> r)."""
        s = _re.sub(r"\\x([0-9a-fA-F]{2})", lambda m: chr(int(m.group(1), 16)), s)
        s = _re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), s)
        s = _re.sub(r"\\U([0-9a-fA-F]{8})", lambda m: chr(int(m.group(1), 16)), s)
        s = _re.sub(r"\\0?([0-7]{1,3})", lambda m: chr(int(m.group(1), 8)), s)
        return s.replace("\\n", "\n").replace("\\t", "\t").replace("\\r", "\r").replace("\\a", "\a").replace("\\b", "\b").replace("\\f", "\f").replace("\\v", "\v").replace("\\\\", "\\")
    def _subst_output(content):
        """The output of a $(...) / `...` substitution: printf joins its
        arguments with the format's literal separators; echo and others join
        with spaces. Quoted arguments keep their spaces (shlex)."""
        try:
            words = shlex.split(content)
        except ValueError:
            words = content.split()
        if not words:
            return ""
        cmd = words[0]
        if cmd == "printf" and len(words) >= 2:
            fmt = words[1]
            args = words[2:]
            if fmt.startswith("%b"):
                return _unescape(" ".join(args))
            if fmt.startswith("%"):
                seps = _re.split(r"%[a-zA-Z]", fmt)
                out = args[0] if args else ""
                for i, arg in enumerate(args[1:], start=1):
                    sep = seps[i] if i < len(seps) else ""
                    out += sep + arg
                return out
            return _unescape(fmt)
        if cmd == "echo" and "-e" in words:
            return _unescape(" ".join(words[1:]))
        return " ".join(words[1:])
    def _norm_paths(text):
        """Idempotent path normalization: comments out (quote-aware), quotes
        out, 2+ slashes to one, POSIX dot segments collapsed, $IFS to a
        space."""
        held = []
        def _hold(m):
            held.append(m.group(0))
            return "\x00%d\x00" % (len(held) - 1)
        text = _re.sub(r"'[^'\n]*'|\"[^\"\n]*\"", _hold, text)
        text = _re.sub(r"#[^\n]*", "", text)
        for i, q in enumerate(held):
            text = text.replace("\x00%d\x00" % i, q)
        text = text.replace('"', "").replace("'", "")
        for _ in range(4):
            text2 = _re.sub(r"/{2,}", "/", text)
            text2 = _re.sub(r"/\./", "/", text2)
            text2 = _re.sub(r"(^|/)\./", r"\1", text2)
            text2 = _re.sub(r"/[^/]+/\.\./", "/", text2)
            text2 = _re.sub(r"(^|/)\.\./", r"\1", text2)
            if text2 == text:
                break
            text = text2
        return text.replace("$IFS", " ").replace("${IFS}", " ")
    def _shell_resolve(line, env_ctx=None):
        """Normalize a shell line to what the shell resolves: line
        continuations joined, $(...) and backtick substitutions reduced to
        their outputs, ${VAR:-default} resolved, simple VAR=value assignments
        substituted, env-context variables substituted (values normalized,
        prefix-safe), then paths normalized idempotently."""
        resolved = line.replace("\\\n", "")
        for _ in range(8):
            resolved2 = _re.sub(r"\$\(([^()]*)\)", lambda m: _subst_output(m.group(1)), resolved)
            resolved2 = _re.sub(r"`([^`]*)`", lambda m: _subst_output(m.group(1)), resolved2)
            if resolved2 == resolved:
                break
            resolved = resolved2
        resolved = _re.sub(r"\$\{[A-Za-z_][A-Za-z0-9_]*:-([^}]*)\}", r"\1", resolved)
        for m in _re.finditer(r"(?<![$\w])([A-Za-z_][A-Za-z0-9_]*)=([^;\s|&]+)", resolved):
            var, val = m.group(1), m.group(2)
            norm_val = _norm_paths(val)
            resolved = resolved.replace("${" + var + "}", norm_val)
            resolved = _re.sub(r"\$" + var + r"(?![A-Za-z0-9_])", norm_val, resolved)
        if env_ctx:
            for var, val in env_ctx.items():
                norm_val = _norm_paths(val)
                resolved = resolved.replace("${" + var + "}", norm_val)
                resolved = _re.sub(r"\$" + var + r"(?![A-Za-z0-9_])", norm_val, resolved)
        return _norm_paths(resolved)
    # The single-implementation property: each staging function appears exactly
    # once across all run steps, in its pinned step — no duplicated call sites.
    def _py_resolve(text):
        """Normalize python code: comments out (quote-aware), quotes and
        string-concat pluses out, continuations joined, escape sequences
        decoded, parens collapsed to fixpoint, whitespace collapsed, so
        'shu'+'til' and 'bot/'+'receipts' resolve to their literals."""
        text = text.replace('"', "").replace("'", "").replace("+", "").replace("\\\n", "")
        text = _re.sub(r"\\x([0-9a-fA-F]{2})", lambda m: chr(int(m.group(1), 16)), text)
        text = _re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), text)
        text = _re.sub(r"\\U([0-9a-fA-F]{8})", lambda m: chr(int(m.group(1), 16)), text)
        text = _re.sub(r"\\0?([0-7]{1,3})", lambda m: chr(int(m.group(1), 8)), text)
        while True:
            collapsed, n = _re.subn(r"\([^()]*\n[^()]*\)", lambda m: m.group(0).replace("\n", ""), text)
            if n > 0:
                text = collapsed
                continue
            collapsed2, n2 = _re.subn(r"\([^()]*\([^()]*\)", lambda m: m.group(0)[0] + m.group(0)[1:-1].replace("(", "", 1), text)
            if n2 == 0:
                break
            text = collapsed2
        return _re.sub(r"[ \t]+", "", text)
    staging_counts = {}
    for job_name, step_name, step_run in all_run_steps:
        code_lines = [ln for ln in _shell_resolve(step_run, _env_ctx_for(job_name, step_name)).splitlines() if ln.strip() and not ln.strip().startswith("#")]
        code = _py_resolve("\n".join(code_lines))
        for fn in ("stage_verify_bundle", "stage_verify_logs", "sync_ledger_artifacts"):
            n = code.count(fn)
            if n:
                staging_counts.setdefault(fn, []).append((job_name, step_name, n))
    for fn, sites in staging_counts.items():
        assert len(sites) == 1 and sites[0][2] == 1, f"{fn} has duplicated call sites: {sites}"
    assert staging_counts["stage_verify_bundle"][0][1] == "Stage verify bundle"
    assert staging_counts["stage_verify_logs"][0][1] == "Stage verify receipts"
    assert staging_counts["sync_ledger_artifacts"][0][1] == "Sync ledger artifacts into the ops-state checkout"
    # The watch step is a single bot command line — no appended staging sites.
    assert watch["run"].strip() == "python3 bot/backlog_watch.py --state bot/state.json --receipts-file /tmp/verify-receipts.json --record --packets --durable-ops-state", f"watch step run drifted: {watch['run'][:120]}"
    _check_exprs(yaml.safe_dump(doc), "workflow")
    # Non-run-step surfaces pinned: triggers, permissions, concurrency,
    # runners, timeouts, and the with-keys of the action steps.
    on_a, on_b = doc.get("on"), doc.get(True)
    assert on_a is None or on_b is None or on_a == on_b, f"on: shadowed: {on_a} vs {on_b}"
    on_triggers = on_a if on_a is not None else on_b
    assert isinstance(on_triggers, dict) and set(on_triggers.keys()) == {"schedule", "workflow_dispatch"} and on_triggers.get("schedule") == [{"cron": "7,37 * * * *"}], f"workflow triggers drifted: {on_triggers}"
    assert doc.get("permissions") == {}, f"workflow permissions drifted: {doc.get('permissions')}"
    conc = doc.get("concurrency") or {}
    assert conc.get("group") == "backlog-watch-${{ github.ref }}" and conc.get("cancel-in-progress") is False, f"concurrency drifted: {conc}"
    for job_name, runner, timeout, perms in (
        ("verify", "ubuntu-latest", 15, {"contents": "read"}),
        ("watch", "ubuntu-latest", 20, {"contents": "write", "issues": "write"}),
    ):
        j = doc["jobs"][job_name]
        assert j.get("runs-on") == runner and j.get("timeout-minutes") == timeout, f"{job_name} job surface drifted: runs-on {j.get('runs-on')} timeout {j.get('timeout-minutes')}"
        assert j.get("permissions") == perms, f"{job_name} permissions drifted: {j.get('permissions')}"
        assert "strategy" not in j and "container" not in j and "concurrency" not in j, f"{job_name} job has strategy/container/concurrency"
        for s in j["steps"]:
            assert "timeout-minutes" not in s, f"{job_name} step {s.get('name', s.get('uses', ''))} has timeout-minutes"
    with_key_sets = {
        "Restore watch state": {"path", "key", "restore-keys"},
        "Download verify receipts": {"name", "path"},
        "Upload verify receipts": {"name", "path", "retention-days"},
    }
    for job_name in ("verify", "watch"):
        for s in doc["jobs"][job_name]["steps"]:
            sname = s.get("name")
            if sname in with_key_sets:
                assert set((s.get("with") or {}).keys()) == with_key_sets[sname], f"{sname} with-keys drifted: {set((s.get('with') or {}).keys())}"
            elif s.get("uses") == "actions/setup-python@v5":
                assert set((s.get("with") or {}).keys()) == {"python-version"}, "setup-python with-keys drifted"
    for job_name, step_name, step_run in all_run_steps:
        env_ctx = _env_ctx_for(job_name, step_name)
        _check_exprs(step_run, f"{job_name}/{step_name} run")
        if step_name in ("Run read-only verification instruments", "Stage verify bundle", "Stage verify receipts", "Commit ledger to ops-state (main stays clean)"):
            assert step_run.lstrip().startswith("set -euo pipefail"), f"{job_name}/{step_name} lost its errexit guard"
        assert not _re.search(r"set\s*\+e|set\s*\+o\s*(?:errexit|pipefail)|bash\s*\+e", _shell_resolve(step_run, env_ctx)), f"{job_name}/{step_name} disables errexit or pipefail"
        # Cross-line resolution: assignments on earlier lines resolve into later
        # lines (P=/tmp/; Q=verify-bundle; dd ... of=$P$Q/... is what the shell
        # runs), so the whole run is resolved before the per-line check.
        resolved_run = _py_resolve(_shell_resolve(step_run, env_ctx))
        known_resolved = [_py_resolve(_shell_resolve(k, env_ctx)) for k in known_good.get(step_name, [])]
        for line in resolved_run.splitlines():
            if any(ev in line for ev in evidence_paths):
                assert line.strip() in known_resolved, f"{job_name}/{step_name} has an unguarded evidence reference: {line.strip()[:120]}"
        for kg in known_resolved:
            assert resolved_run.count(kg) == 1, f"{job_name}/{step_name} duplicates a pinned line: {kg[:80]}"
        if step_name == "Commit ledger to ops-state (main stays clean)":
            assert resolved_run.count("||") == 1 and "rebase--abort2>/dev/null||true" in resolved_run, f"{job_name}/{step_name} lost its pinned rebase guard"
        else:
            assert "||" not in resolved_run, f"{job_name}/{step_name} has an unguarded ||: {resolved_run[resolved_run.find('||')-40:resolved_run.find('||')+40]}"
        for line in step_run.splitlines():
            if ";" not in line:
                continue
            if line.strip() in known_good.get(step_name, []):
                continue
            if line.strip() == 'print(f"::warning::Verification instrument {name} {result}; inspect the verify-receipts artifact.")':
                continue
            # Quote-aware for every line, not just echo/printf/print: a
            # semicolon inside a quoted string (shell or inline Python) is
            # never a statement separator, so strip quoted spans first.
            check_line = _re.sub(r'"[^"]*"|\'[^\']*\'', "", line)
            for seg in check_line.split(";")[1:]:
                seg = seg.strip()
                if seg and seg not in ("then", "do", "done", "fi", "esac", "elif", "else"):
                    assert False, f"{job_name}/{step_name} swallows via ;: {line.strip()[:80]}"
        # Swallows: any 2> /dev/null variant (spacing included) is forbidden
        # outside the commit's single rebase-abort cleanup.
        if step_name == "Commit ledger to ops-state (main stays clean)":
            null_redirects = _re.findall(r"(?:[12]?>|&>)\s*[^;\n|]*?null", resolved_run)
            assert len(null_redirects) == 1 and "rebase --abort 2>/dev/null || true" in step_run, f"commit step swallow drifted: {null_redirects}"
            ignored_failures = _re.findall(r"\|\|\s*(?:true|:|echo|printf|exit\s*0|sh\s*-c|bash\s*-c|xargs|env\s+true|env\s+-i\s+true|/bin/true|/usr/bin/true|command\s+true|exec\s+true)", _shell_resolve(step_run, env_ctx), _re.IGNORECASE)
            assert len(ignored_failures) == 1, f"commit step has more than the rebase-abort || true: {ignored_failures}"
        else:
            assert not _re.search(r"(?:[12]?>|&>)\s*[^;\n|]*?null", resolved_run), f"{job_name}/{step_name} has a swallowed command"
            assert not _re.search(r"\|\|\s*(?:true|:|echo|printf|exit\s*0|sh\s*-c|bash\s*-c|xargs|env\s+true|env\s+-i\s+true|/bin/true|/usr/bin/true|command\s+true|exec\s+true)", _shell_resolve(step_run, env_ctx), _re.IGNORECASE), f"{job_name}/{step_name} has a general || true"
        # Destroys: no rm at all outside the WasmEdge install's temp-dir trap.
        if step_name == "Install WasmEdge (pinned release archive + SHA-256)":
            assert step_run.count("rm") == 1 and "trap 'rm -rf \"$tmp\"' EXIT" in step_run, "wasmedge step's only rm must be the trap's single rm -rf \"$tmp\""
        else:
            assert not _re.search(r"\brm\b", _shell_resolve(step_run, env_ctx)), f"{job_name}/{step_name} destroys chain evidence"
        assert not _re.search(r"-delete\b", _shell_resolve(step_run, env_ctx)), f"{job_name}/{step_name} has a find -delete destroy"
        py_code = _py_resolve(_shell_resolve(step_run, env_ctx))
        assert "map(chr" not in py_code and "chr(" not in py_code and not _re.search(r"(?<![a-z_])bytes", py_code), f"{job_name}/{step_name} constructs names or bytes dynamically"
        assert "getattr(" not in py_code and "__import__(" not in py_code and "importlib.import_module" not in py_code, f"{job_name}/{step_name} uses dynamic dispatch"
        assert "__builtins__" not in py_code and "vars(" not in py_code, f"{job_name}/{step_name} uses dictionary dispatch"
        assert "subprocess" not in py_code and not _re.search(r"\beval\b", py_code) and "exec(" not in py_code, f"{job_name}/{step_name} executes dynamic code"
        assert not _re.search(r"os\.system\(|os\.spawn|os\.posix_spawn|os\.exec|pty\.spawn|pty\.fork|compile\(|runpy|ctypes|io\.open\(|codecs\.open\(|builtins\.open\(|\bposix_spawn\b|\bspawnv\b|from os import", py_code), f"{job_name}/{step_name} executes or opens via primitives"
        assert not _re.search(r"from os import|\bposix_spawn\b", _re.sub(r"\s+", " ", step_run)), f"{job_name}/{step_name} imports or spawns via os (raw)"
        assert "%" not in py_code, f"{job_name}/{step_name} formats strings (opaque construction)"
        if step_name == "Summarize verification instruments":
            pinned_f_lines = {
                'print(f"::error::Cannot read verification receipts: {error}")',
                'f"failed (exit {status})" if valid_exit else "unavailable or invalid"',
                'lines.append(f"- {name}: {result}")',
                'print(f"::warning::Verification instrument {name} {result}; inspect the verify-receipts artifact.")',
            }
            for pl in pinned_f_lines:
                assert pl in step_run, f"{job_name}/{step_name} lost a pinned f-string line: {pl[:60]}"
            for line in step_run.splitlines():
                if _re.search(r'(?i)(?<![a-zA-Z0-9_])(?:fr|rf|f)(["\']|\\)', line):
                    assert line.strip() in pinned_f_lines, f"{job_name}/{step_name} has an unpinned f-string: {line.strip()[:80]}"
        else:
            assert not _re.search(r'(?i)(?<![a-zA-Z0-9_])(?:fr|rf|f)(["\']|\\)', step_run), f"{job_name}/{step_name} uses f-strings (opaque construction)"
        assert not _re.search(r"base64\s*\$?-d|base64\s*\$?--decode|xxd\s*\$?-r|<<<|openssl\s+enc|perl\s+-M|gzip\s+-dc|uudecode|\|\s*(?:/bin/sh|/bin/bash|env\s+sh|xargs\s+sh|sh|bash)\b", _shell_resolve(step_run, env_ctx).replace("${IFS}", " ")), f"{job_name}/{step_name} decodes opaque payloads"
        assert ".join([" not in py_code and ".join(list([" not in py_code and ".join((" not in py_code and ".format" not in py_code, f"{job_name}/{step_name} constructs names via char lists or format"
        for _m in _re.finditer(r"\[(\d*):(\d*)(?::\d+)?\]", py_code):
            _start = _m.group(1) or "0"
            _end = _m.group(2)
            assert not (_end and _start == _end), f"{job_name}/{step_name} uses an empty slice"
        assert "unlink(" not in py_code and "os.remove(" not in py_code and "rmdir(" not in py_code and "rglob(" not in py_code and "glob(" not in py_code, f"{job_name}/{step_name} destroys via python primitives"
        arith_stripped = _re.sub(r"\$\(\([^)]*\)\)", "", _shell_resolve(step_run, env_ctx))
        assert "*" not in arith_stripped, f"{job_name}/{step_name} uses glob paths"
        if step_name == "Summarize verification instruments":
            assert py_code.count("open(") == 1 and "GITHUB_STEP_SUMMARY" in py_code, "summarize step's only open( must be the step summary"
        else:
            assert "open(" not in py_code, f"{job_name}/{step_name} opens a file"
        assert "os.rename(" not in py_code and "os.replace(" not in py_code and "os.link(" not in py_code and "os.symlink(" not in py_code and "os.truncate(" not in py_code and ".rename(" not in py_code and ".replace(" not in py_code, f"{job_name}/{step_name} copies or destroys via os/pathlib primitives"
        assert "globals()" not in py_code and "os.path.join(" not in py_code, f"{job_name}/{step_name} uses globals or path construction"
        assert not _re.search(r"git\s+[^;\n|]*?(?:reset\s*--hard|checkout\s*--|clean\b)", _shell_resolve(step_run, env_ctx)), f"{job_name}/{step_name} has a git destroy verb"
        # No pathlib writes targeting the chain's evidence paths (a pathlib copy
        # site into receipts/bundle is a staging site in disguise); the restore
        # step's state-file writes are not evidence copies.
        assert not _re.search(r"(?:write_bytes|write_text)\([^)]*(?:receipts|verify-bundle|_ops_state)", py_code), f"{job_name}/{step_name} has a pathlib write site on the evidence paths"
        assert not _re.search(r"(?:receipts|verify-bundle|_ops_state)[^;\n|]*\.(?:write_bytes|write_text)\(", py_code), f"{job_name}/{step_name} has a pathlib write site on the evidence paths (receiver position)"
        if step_name == "Restore state and batch-state from the ops-state ledger":
            assert len(_re.findall(r"shutil\.(copy|copy2|copyfile|copytree|move|rmtree)", step_run)) == 1, "restore step must have exactly one shutil copy"
            assert "copytree(receipts, pathlib.Path(\"bot/receipts\")" in step_run, "restore copytree must target bot/receipts"
            assert "/tmp/verify-bundle" not in step_run, "restore step must not touch the bundle"
        else:
            assert "shutil" not in _py_resolve(step_run), f"{job_name}/{step_name} has an ad-hoc shutil site"
        if step_name == "Install WasmEdge (pinned release archive + SHA-256)":
            # The install exception is count-bound and destination-bound: at
            # most two cp -a, each ending in $HOME/.wasmedge (the last operand
            # is the destination).
            assert step_run.count("cp -a") <= 2, "wasmedge step has more than two cp -a calls"
            for line in step_run.splitlines():
                if "cp -a" in line:
                    assert line.rstrip().endswith('"$HOME/.wasmedge/"') or line.rstrip().endswith("$HOME/.wasmedge/"), f"wasmedge cp -a must end in $HOME/.wasmedge: {line}"
            stripped = step_run.replace("cp -a", "cp-a")
            assert not _re.search(r"(?<![\w-])(cp|install|mv|rsync)(\s|,|$)", stripped), "wasmedge step has a non-install copy command"
        elif step_name in ("Install verification Python deps", "Install academic-research-kernel"):
            # pip install is a package install, not a file copy.
            stripped = _shell_resolve(step_run, env_ctx).replace("pip install", "pip-install")
            assert not _re.search(r"(?<![\w-])(cp|install|mv|rsync)(\s|,|$)", stripped), f"{job_name}/{step_name} has a copy command"
        else:
            assert not _re.search(r"(?<![\w-])(cp|install|mv|rsync)(\s|,|$)", _shell_resolve(step_run, env_ctx)), f"{job_name}/{step_name} has a copy command"
    # The cross-job edge is pinned: the watch job consumes the verify job's
    # artifact only through needs.
    assert doc["jobs"]["watch"].get("needs") in ("verify", ["verify"]), f"watch job needs drifted: {doc['jobs']['watch'].get('needs')}"
    # No step in either job may carry a skipping if: condition or
    # continue-on-error — a skipped or failed-but-continued stage leaves stale
    # evidence to reach the pushed tip.
    always_steps = {"Summarize verification instruments", "Upload verify receipts"}
    for job_name in ("verify", "watch"):
        for s in doc["jobs"][job_name]["steps"]:
            cond = s.get("if")
            sname = s.get("name", s.get("uses", ""))
            if sname in always_steps:
                assert str(cond).strip() == "always()", f"{sname} lost its always()"
            else:
                assert cond is None, f"{job_name} step {sname} has an if: {cond}"
            assert not s.get("continue-on-error"), f"{job_name} step {sname} has continue-on-error"
        job_cond = doc["jobs"][job_name].get("if")
        assert job_cond is None, f"{job_name} job has an if: {job_cond}"
        assert not doc["jobs"][job_name].get("continue-on-error"), f"{job_name} job has continue-on-error"
        for key, val in (doc["jobs"][job_name].get("env") or {}).items():
            val_str = str(val)
            _check_exprs(val_str, f"{job_name} job env {key}")
            assert not _re.search(r"[>|;&`]|\$\(", val_str), f"{job_name} job env {key} carries shell command content: {val_str[:60]}"
            expr_stripped = _re.sub(r"\$\{\{.*?\}\}", "", val_str, flags=_re.DOTALL)
            assert not _re.search(r"\s", expr_stripped.strip()), f"{job_name} job env {key} is a command phrase: {val_str[:60]}"
            if "/" not in expr_stripped.strip():
                norm_val = _re.sub(r"[^a-z0-9]", "", expr_stripped.strip().lower())
                assert not _re.search(r"^[a-z][a-z0-9]{0,15}$", norm_val), f"{job_name} job env {key} is a command word: {val_str[:60]}"
            assert "/dev/null" not in val_str and not any(ev in val_str for ev in evidence_paths), f"{job_name} job env {key} targets null or the evidence: {val_str[:60]}"
            assert "*" not in val_str, f"{job_name} job env {key} carries a glob: {val_str[:60]}"
    for key, val in (doc.get("env") or {}).items():
        val_str = str(val)
        _check_exprs(val_str, f"workflow env {key}")
        assert not _re.search(r"[>|;&`]|\$\(", val_str), f"workflow env {key} carries shell command content: {val_str[:60]}"
        expr_stripped = _re.sub(r"\$\{\{.*?\}\}", "", val_str, flags=_re.DOTALL)
        assert not _re.search(r"\s", expr_stripped.strip()), f"workflow env {key} is a command phrase: {val_str[:60]}"
        if "/" not in expr_stripped.strip():
            norm_val = _re.sub(r"[^a-z0-9]", "", expr_stripped.strip().lower())
            assert not _re.search(r"^[a-z][a-z0-9]{0,15}$", norm_val), f"workflow env {key} is a command word: {val_str[:60]}"
        assert "/dev/null" not in val_str and not any(ev in val_str for ev in evidence_paths), f"workflow env {key} targets null or the evidence: {val_str[:60]}"
        assert "*" not in val_str, f"workflow env {key} carries a glob: {val_str[:60]}"
    # Step names are unique: a duplicate named step would hide behind the
    # first-match lookups.
    for job_name in ("verify", "watch"):
        names = [s.get("name", "") for s in doc["jobs"][job_name]["steps"] if s.get("name")]
        dupes = {n for n in names if names.count(n) > 1}
        assert not dupes, f"{job_name} job has duplicate step names: {dupes}"
    # The step sequences are exact — every step, named or not: no extra steps,
    # no reorders, no hidden uses: steps. Unnamed steps are identified by their
    # action, and their payloads must not target the evidence paths (the pinned
    # upload/download steps are the only with.path on the bundle).
    host_checkout = "Check out the pinned Hermes host"
    checkout_pins = {
        host_checkout: ("NousResearch/hermes-agent", "a97930ecec60363a236a436391b7092df86aee40", "host"),
        "Instrument kit — enforcement-evidence (pinned ref)": ("c0wb0yp0tat0/enforcement-evidence", "ab3926c2ad2dc6c990e33f476252fa9bf0956dde", "enforcement-evidence"),
        "Instrument kit — portable-instrument-kit (pinned ref)": ("c0wb0yp0tat0/portable-instrument-kit", "863ef9051868cfec5bcad174bddb5afb77ce62a7", "portable-instrument-kit"),
        "Partner plugin — hermes-memory-chain (pinned ref)": ("kvnloo/hermes-memory-chain", "54225890294f35b7a5c9e13372a192929689a9de", "hermes-memory-chain"),
        "Ledger checkout — ops-state (dedicated subdir)": ("", "ops-state", "_ops_state"),
    }
    for job_name in ("verify", "watch"):
        for s in doc["jobs"][job_name]["steps"]:
            if s.get("uses") == "actions/checkout@v4" or s.get("name") == host_checkout:
                if s.get("name"):
                    expected = checkout_pins.get(s["name"])
                    assert expected is not None, f"{job_name} checkout step {s['name']} is not pinned"
                    repo, ref, path = expected
                    w = s.get("with") or {}
                    expected_keys = {"repository", "ref", "path"} if repo else {"ref", "path"}
                    if s["name"] == host_checkout:
                        expected_keys.add("persist-credentials")
                        assert w.get("persist-credentials") is False, "host checkout must not persist credentials"
                    assert set(w.keys()) == expected_keys, f"{job_name} step {s['name']} with keys drifted: {set(w.keys())}"
                    assert w.get("repository", "") == repo, f"{job_name} step {s['name']} repository drifted: {w.get('repository')}"
                    assert str(w.get("ref", "")) == ref, f"{job_name} step {s['name']} ref drifted: {w.get('ref')}"
                    assert w.get("path", "") == path, f"{job_name} step {s['name']} path drifted: {w.get('path')}"
                else:
                    assert not s.get("with"), f"{job_name} unnamed checkout carries with: {s.get('with')}"
    named_uses = {
        host_checkout: "actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803",
        "Instrument kit — enforcement-evidence (pinned ref)": "actions/checkout@v4",
        "Instrument kit — portable-instrument-kit (pinned ref)": "actions/checkout@v4",
        "Partner plugin — hermes-memory-chain (pinned ref)": "actions/checkout@v4",
        "Upload verify receipts": "actions/upload-artifact@v4",
        "Download verify receipts": "actions/download-artifact@v4",
        "Ledger checkout — ops-state (dedicated subdir)": "actions/checkout@v4",
        "Restore watch state": "actions/cache@v4",
    }
    for job_name in ("verify", "watch"):
        for s in doc["jobs"][job_name]["steps"]:
            if s.get("name"):
                if "uses" in s:
                    assert s["uses"] == named_uses.get(s["name"]), f"{job_name} step {s['name']} uses drifted: {s.get('uses')}"
                else:
                    assert s["name"] not in named_uses, f"{job_name} step {s['name']} lost its action"
    verify_all = [s.get("name", s.get("uses", "")) for s in doc["jobs"]["verify"]["steps"]]
    watch_all = [s.get("name", s.get("uses", "")) for s in steps]
    assert verify_all == ["actions/checkout@v4", "Instrument kit — enforcement-evidence (pinned ref)", "Instrument kit — portable-instrument-kit (pinned ref)", "Partner plugin — hermes-memory-chain (pinned ref)", "actions/setup-python@v5", "Install verification Python deps", "Install WasmEdge (pinned release archive + SHA-256)", host_checkout, "Run inline test suite", "Test WASI comparator failure handling", "Run read-only verification instruments", "Stage verify bundle", "Summarize verification instruments", "Upload verify receipts"], f"verify job sequence drifted: {verify_all}"
    assert watch_all == ["actions/checkout@v4", "Ledger checkout — ops-state (dedicated subdir)", "Restore watch state", "Restore state and batch-state from the ops-state ledger", "Download verify receipts", "Stage verify receipts", "actions/setup-python@v5", "Install academic-research-kernel", "Watch backlog and repo-local packets", "Sync ledger artifacts into the ops-state checkout", "Commit ledger to ops-state (main stays clean)"], f"watch job sequence drifted: {watch_all}"
    for job_name in ("verify", "watch"):
        for s in doc["jobs"][job_name]["steps"]:
            if "uses" in s and s.get("name") not in ("Upload verify receipts", "Download verify receipts"):
                wp = (s.get("with") or {}).get("path", "")
                wp_str = " ".join(wp) if isinstance(wp, list) else str(wp)
                assert "receipts" not in wp_str and "verify-bundle" not in wp_str, f"{job_name} step {s.get('name', s.get('uses'))} with.path targets the evidence: {wp_str}"
                _check_exprs(wp_str, f"{job_name} step {s.get('name', s.get('uses'))} with.path")
            for wkey, wval in (s.get("with") or {}).items():
                _check_exprs(str(wval), f"{job_name} step {s.get('name', s.get('uses', ''))} with.{wkey}")
                wval_str = str(wval)
                if s.get("name") in ("Upload verify receipts", "Download verify receipts") and wkey in ("name", "path"):
                    continue  # the artifact name and bundle path are pinned separately
                if s.get("name") == "Restore watch state" and wkey == "path" and wval_str == "bot/state.json":
                    continue  # the state cache path is pinned separately
                assert not any(ev in wval_str for ev in evidence_paths), f"{job_name} step {s.get('name', s.get('uses', ''))} with.{wkey} targets the evidence: {wval_str}"
                if s.get("uses") == "actions/checkout@v4" or s.get("name") == host_checkout:
                    continue  # checkout with values are pinned per step
                expr_stripped = _re.sub(r"\$\{\{.*?\}\}", "", wval_str, flags=_re.DOTALL)
                assert not _re.search(r"\s", expr_stripped.strip()), f"{job_name} step {s.get('name', s.get('uses', ''))} with.{wkey} is a command phrase: {wval_str[:60]}"
                if "/" not in expr_stripped.strip():
                    norm_wval = _re.sub(r"[^a-z0-9]", "", expr_stripped.strip().lower())
                    assert not _re.search(r"^[a-z][a-z0-9]{0,15}$", norm_wval), f"{job_name} step {s.get('name', s.get('uses', ''))} with.{wkey} is a command word: {wval_str[:60]}"
            for key, val in (s.get("env") or {}).items():
                val_str = str(val)
                _check_exprs(val_str, f"{job_name} step {s.get('name', s.get('uses', ''))} env {key}")
                assert not _re.search(r"[>|;&`]|\$\(", val_str), f"{job_name} step {s.get('name', s.get('uses', ''))} env {key} carries shell command content: {val_str[:60]}"
                expr_stripped = _re.sub(r"\$\{\{.*?\}\}", "", val_str, flags=_re.DOTALL)
                assert not _re.search(r"\s", expr_stripped.strip()), f"{job_name} step {s.get('name', s.get('uses', ''))} env {key} is a command phrase: {val_str[:60]}"
                if "/" not in expr_stripped.strip():
                    norm_val = _re.sub(r"[^a-z0-9]", "", expr_stripped.strip().lower())
                    assert not _re.search(r"^[a-z][a-z0-9]{0,15}$", norm_val), f"{job_name} step {s.get('name', s.get('uses', ''))} env {key} is a command word: {val_str[:60]}"
                if s.get("name") == "Summarize verification instruments" and key == "RECEIPTS_FILE" and val_str == "/tmp/verify-receipts.json":
                    continue  # the pinned receipts-file env
                assert "/dev/null" not in val_str and not any(ev in val_str for ev in evidence_paths), f"{job_name} step {s.get('name', s.get('uses', ''))} env {key} targets null or the evidence: {val_str[:60]}"
                assert "*" not in val_str, f"{job_name} step {s.get('name', s.get('uses', ''))} env {key} carries a glob: {val_str[:60]}"
                if any(ev in val_str for ev in evidence_paths):
                    assert s.get("name") == "Summarize verification instruments" and key == "RECEIPTS_FILE" and val_str == "/tmp/verify-receipts.json", f"{job_name} step {s.get('name', s.get('uses', ''))} env {key} targets the evidence: {val_str}"
    # The chain order is pinned end to end: producer staging < upload < restore <
    # download < stage < watch < sync < commit — the artifact must exist before it
    # is consumed, and the restore must land before the stage prunes.
    verify_names = [s.get("name", "") for s in doc["jobs"]["verify"]["steps"]]
    watch_names = [s.get("name", "") for s in steps]
    assert verify_names.index("Stage verify bundle") < verify_names.index("Upload verify receipts"), "producer staging must precede upload"
    assert watch_names.index("Restore state and batch-state from the ops-state ledger") < watch_names.index("Download verify receipts") < watch_names.index("Stage verify receipts") < watch_names.index("Watch backlog and repo-local packets") < watch_names.index("Sync ledger artifacts into the ops-state checkout") < watch_names.index("Commit ledger to ops-state (main stays clean)"), "chain order drifted"
    # The producer side (verify job) must call the single implementation too:
    # the dedicated step's call line must carry it — no inline copy commands, no
    # swallow, no ad-hoc staging (a comment mentioning the name must not satisfy
    # the pin).
    verify_steps = doc["jobs"]["verify"]["steps"]
    bundle_step = next(s for s in verify_steps if s.get("name") == "Stage verify bundle")
    bundle_lines = [ln.strip() for ln in bundle_step["run"].splitlines()
                    if ln.strip() and not ln.strip().startswith("#")]
    assert len(bundle_lines) == 2 and bundle_lines[0] == "set -euo pipefail"
    expected_bundle = "python3 -c \"import pathlib, sys; sys.path.insert(0, 'bot'); import backlog_watch as bw; bw.stage_verify_bundle(pathlib.Path('/tmp/verify-receipts.json'), pathlib.Path('/tmp/verify-bundle'), pathlib.Path('bot/receipts'))\""
    assert bundle_lines[1] == expected_bundle, f"unexpected producer call line: {bundle_lines[1]}"
    assert "2>/dev/null || true" not in bundle_step["run"]
    assert not _re.search(r"(?<![\w-])(cp|install|mv|rsync)(\s|,|$)", bundle_step["run"])
    # The sync call line must be exact too: no appended duplicates after it.
    sync_lines = [ln.strip() for ln in sync["run"].splitlines()
                  if ln.strip() and not ln.strip().startswith("#")]
    sync_call = next(ln for ln in sync_lines if "sync_ledger_artifacts" in ln)
    assert sync_call == "bw.sync_ledger_artifacts(pathlib.Path(\".\"), pathlib.Path(\"_ops_state/bot\"), pathlib.Path(\"bot/state.json\"))", f"unexpected sync call line: {sync_call}"
    # No residual ad-hoc copy site: the receipts copy lives in stage_verify_logs.
    # Structural, not syntax-specific: the step's run must be exactly the set line
    # plus the single-implementation call — no shell copy command, no inline
    # shutil, no tab-variant escapes.
    lines = [ln.strip() for ln in stage["run"].splitlines()
             if ln.strip() and not ln.strip().startswith("#")]
    assert len(lines) == 2 and lines[0] == "set -euo pipefail", f"unexpected stage run: {lines}"
    # The call line must be exactly the single-implementation call, ending with it:
    # no appended '; rsync ...' or other duplicate staging sites.
    call = lines[1]
    expected = "python3 -c \"import pathlib, sys; sys.path.insert(0, 'bot'); import backlog_watch as bw; bw.stage_verify_logs(pathlib.Path('/tmp/verify-bundle'), pathlib.Path('bot/receipts'), pathlib.Path('/tmp/verify-receipts.json'))\""
    assert call == expected, f"unexpected call line: {call}"
    assert "shutil" not in stage["run"]
    assert not _re.search(r"(?<![\w-])(cp|install|mv|rsync)(\s|,|$)", stage["run"])


def _stage_step_run() -> str:
    import yaml
    doc = yaml.safe_load((Path(bw.ROOT) / ".github" / "workflows" / "backlog-watch.yml").read_text(encoding="utf-8"))
    steps = doc["jobs"]["watch"]["steps"]
    stage = next(s for s in steps if s.get("name") == "Stage verify receipts")
    return stage["run"]


def _run_stage_step(workspace: Path, bundle: Path, receipts_file: Path) -> subprocess.CompletedProcess:
    """Execute the REAL 'Stage verify receipts' step (its run string, paths
    substituted) in a temp workspace — the wiring must be pinned, not the function."""
    return _run_staging(_stage_step_run(), workspace, bundle, receipts_file)


def _run_staging(script, workspace, bundle, receipts_file):
    # Do not interpolate the runner's native temp path into quoted Python source.
    for name, path in (("verify-bundle", bundle), ("verify-receipts.json", receipts_file)):
        script = script.replace("/tmp/" + name, Path(os.path.relpath(path, workspace)).as_posix())
    return _workflow(script, cwd=workspace)


def test_stage_step_cleans_stale_logs_when_bundle_has_none(tmp_path):
    """A run whose instruments were all skipped must not re-sync the previous run's logs.

    The watch job restores bot/receipts from the ops-state ledger (which holds the last
    run's instrument logs). If the current bundle carries no logs, those restored logs
    are stale evidence: the receipts say 'skipped' but the logs show the old run's output.
    The stage step must drop them so the ledger's evidence matches its record.
    """
    workspace = tmp_path / "ws"
    _seed_bot_package(workspace)
    (workspace / "bot" / "receipts").mkdir(parents=True)
    (workspace / "bot" / "receipts" / "read-restore.log").write_text("RUN-N output\n", encoding="utf-8")
    (workspace / "bot" / "receipts" / "wasi-case-table.log").write_text("RUN-N output\n", encoding="utf-8")
    bundle = tmp_path / "bundle"
    (bundle / "logs").mkdir(parents=True)
    (bundle / "verify-receipts.json").write_text(json.dumps({
        "read-restore": {"exit": None, "signal": "skipped (instrument not present on this host)"},
        "wasi-case-table": {"exit": None, "signal": "skipped (instrument not present on this host)"},
        "proto": {"exit": 0, "signal": "passed"},
    }), encoding="utf-8")
    receipts_file = tmp_path / "verify-receipts.json"
    out = _run_stage_step(workspace, bundle, receipts_file)
    assert out.returncode == 0, out.stderr
    remaining = sorted(p.name for p in (workspace / "bot" / "receipts").glob("*.log"))
    assert remaining == [], f"stale logs survived a no-log run: {remaining}"


def test_stage_step_keeps_logs_when_bundle_has_them(tmp_path):
    """Negative control: a bundle that carries logs stages them (and does not clean them)."""
    workspace = tmp_path / "ws"
    _seed_bot_package(workspace)
    (workspace / "bot" / "receipts").mkdir(parents=True)
    bundle = tmp_path / "bundle"
    (bundle / "logs").mkdir(parents=True)
    (bundle / "logs" / "read-restore.log").write_text("RUN-N+1 output\n", encoding="utf-8")
    (bundle / "verify-receipts.json").write_text(json.dumps({
        "read-restore": {"exit": 0, "signal": "RECEIPT_SHA256 abc"},
    }), encoding="utf-8")
    receipts_file = tmp_path / "verify-receipts.json"
    out = _run_stage_step(workspace, bundle, receipts_file)
    assert out.returncode == 0, out.stderr
    staged = (workspace / "bot" / "receipts" / "read-restore.log").read_text(encoding="utf-8")
    assert staged == "RUN-N+1 output\n"


def test_stage_step_warns_when_ran_instrument_log_is_missing(tmp_path):
    """An instrument that ran (exit is an int) must have its log in the bundle; a missing
    log is a silent evidence drop and must surface as a warning, not vanish."""
    workspace = tmp_path / "ws"
    _seed_bot_package(workspace)
    (workspace / "bot" / "receipts").mkdir(parents=True)
    bundle = tmp_path / "bundle"
    (bundle / "logs").mkdir(parents=True)
    (bundle / "verify-receipts.json").write_text(json.dumps({
        "read-restore": {"exit": 0, "signal": "RECEIPT_SHA256 abc"},
        "wasi-case-table": {"exit": 1, "signal": "RESULT FAIL"},
    }), encoding="utf-8")
    receipts_file = tmp_path / "verify-receipts.json"
    out = _run_stage_step(workspace, bundle, receipts_file)
    assert out.returncode == 0, out.stderr
    assert "read-restore" in out.stdout and "missing" in out.stdout, f"no warning for missing log: {out.stdout}"


def test_stage_step_no_warning_when_logs_present(tmp_path):
    """Negative control: instruments that ran and have their logs produce no warning."""
    workspace = tmp_path / "ws"
    _seed_bot_package(workspace)
    (workspace / "bot" / "receipts").mkdir(parents=True)
    bundle = tmp_path / "bundle"
    (bundle / "logs").mkdir(parents=True)
    (bundle / "logs" / "read-restore.log").write_text("output\n", encoding="utf-8")
    (bundle / "verify-receipts.json").write_text(json.dumps({
        "read-restore": {"exit": 0, "signal": "RECEIPT_SHA256 abc"},
    }), encoding="utf-8")
    receipts_file = tmp_path / "verify-receipts.json"
    out = _run_stage_step(workspace, bundle, receipts_file)
    assert out.returncode == 0, out.stderr
    assert "missing" not in out.stdout


def test_stage_step_cleans_stale_logs_on_partial_bundle(tmp_path):
    """A partial bundle (proto.log always exists) must still not leave the previous
    run's logs beside receipts that say 'skipped': the stage step's log set must
    match the bundle exactly, not all-or-nothing."""
    workspace = tmp_path / "ws"
    _seed_bot_package(workspace)
    (workspace / "bot" / "receipts").mkdir(parents=True)
    (workspace / "bot" / "receipts" / "read-restore.log").write_text("RUN-N output\n", encoding="utf-8")
    (workspace / "bot" / "receipts" / "wasi-case-table.log").write_text("RUN-N output\n", encoding="utf-8")
    bundle = tmp_path / "bundle"
    (bundle / "logs").mkdir(parents=True)
    (bundle / "logs" / "proto.log").write_text("RUN-N+1 proto output\n", encoding="utf-8")
    (bundle / "verify-receipts.json").write_text(json.dumps({
        "read-restore": {"exit": None, "signal": "skipped (instrument not present on this host)"},
        "wasi-case-table": {"exit": None, "signal": "skipped (instrument not present on this host)"},
        "proto": {"exit": 0, "signal": "passed"},
    }), encoding="utf-8")
    receipts_file = tmp_path / "verify-receipts.json"
    out = _run_stage_step(workspace, bundle, receipts_file)
    assert out.returncode == 0, out.stderr
    remaining = sorted(p.name for p in (workspace / "bot" / "receipts").glob("*.log"))
    assert remaining == ["proto.log"], f"stale logs survived a partial bundle: {remaining}"
    assert (workspace / "bot" / "receipts" / "proto.log").read_text(encoding="utf-8") == "RUN-N+1 proto output\n"


def _gitx(*a: str, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, check=True)


def test_sync_prunes_stale_ledger_logs(tmp_path):
    """End-to-end: the durable ledger's log set must match the workspace's after
    stage -> sync -> commit -> push. The sync's copytree is additive, so stale
    *.log files from a previous run must be pruned or the F1 harm persists on the
    pushed tip. Exercises the real commit/push layer against a bare origin."""
    import yaml
    # A real bare origin + a clone as the ops-state checkout.
    origin = tmp_path / "origin.git"
    _gitx("init", "-q", "--bare", str(origin), cwd=tmp_path)
    workspace = tmp_path / "ws"
    # The production guard (find_spec("backlog_watch")) must pass: the workspace
    # carries the real bot package (backlog_watch imports operations, decisions).
    shutil.copytree(Path(bw.__file__).parent, workspace / "bot", dirs_exist_ok=True)
    (workspace / "bot" / "receipts").mkdir(parents=True)
    (workspace / "bot" / "state.json").write_text("{}", encoding="utf-8")
    (workspace / "bot" / "batch-state.json").write_text("{}", encoding="utf-8")
    (workspace / "bot" / "receipts" / "proto.log").write_text("RUN-N+1\n", encoding="utf-8")
    _gitx("clone", "-q", str(origin), str(workspace / "_ops_state"), cwd=tmp_path)
    ops = workspace / "_ops_state"
    (ops / "bot" / "receipts").mkdir(parents=True)
    (ops / "bot" / "receipts" / "proto.log").write_text("RUN-N\n", encoding="utf-8")
    (ops / "bot" / "receipts" / "read-restore.log").write_text("RUN-N\n", encoding="utf-8")
    (ops / "bot" / "receipts" / "wasi-case-table.log").write_text("RUN-N\n", encoding="utf-8")
    _gitx("-C", str(ops), "add", "-A", cwd=tmp_path)
    _gitx("-C", str(ops), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "seed", cwd=tmp_path)
    _gitx("-C", str(ops), "push", "-q", "origin", "HEAD:ops-state", cwd=tmp_path)
    # Run the real workflow sync step (approval-id checks + single implementation).
    doc = yaml.safe_load((Path(bw.ROOT) / ".github" / "workflows" / "backlog-watch.yml").read_text(encoding="utf-8"))
    steps = doc["jobs"]["watch"]["steps"]
    sync = next(s for s in steps if s.get("name") == "Sync ledger artifacts into the ops-state checkout")
    out = _workflow(sync["run"], cwd=workspace)
    assert out.returncode == 0, out.stderr
    # Commit and push, then inspect the pushed tip's log set.
    _gitx("-C", str(ops), "add", "-A", cwd=tmp_path)
    _gitx("-C", str(ops), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "sync", cwd=tmp_path)
    _gitx("-C", str(ops), "push", "-q", "origin", "HEAD:ops-state", cwd=tmp_path)
    tip = _gitx("ls-tree", "-r", "--name-only", "origin/ops-state", "--", "bot/receipts", cwd=ops)
    tip_logs = sorted(p.split("/")[-1] for p in tip.stdout.splitlines() if p.endswith(".log"))
    assert tip_logs == ["proto.log"], f"stale logs survived to the pushed tip: {tip_logs}"


def test_stage_step_fails_loudly_on_copy_failure(tmp_path):
    """A copy failure must fail the step, never silently destroy the restored evidence."""
    workspace = tmp_path / "ws"
    _seed_bot_package(workspace)
    (workspace / "bot" / "receipts").mkdir(parents=True)
    (workspace / "bot" / "receipts" / "read-restore.log").write_text("RUN-N\n", encoding="utf-8")
    bundle = tmp_path / "bundle"
    (bundle / "logs").mkdir(parents=True)
    (bundle / "logs" / "proto.log").mkdir()  # a directory, not a file: cp fails
    (bundle / "verify-receipts.json").write_text(json.dumps({"proto": {"exit": 0, "signal": "passed"}}), encoding="utf-8")
    receipts_file = tmp_path / "verify-receipts.json"
    out = _run_stage_step(workspace, bundle, receipts_file)
    assert out.returncode != 0, "copy failure was swallowed"


def test_stage_step_warns_and_prunes_log_for_skipped_instrument(tmp_path):
    """A log present for an instrument the receipts say was skipped is stale
    evidence; the stage step must warn and prune it, not re-enter it in the ledger."""
    workspace = tmp_path / "ws"
    _seed_bot_package(workspace)
    (workspace / "bot" / "receipts").mkdir(parents=True)
    bundle = tmp_path / "bundle"
    (bundle / "logs").mkdir(parents=True)
    (bundle / "logs" / "read-restore.log").write_text("stale\n", encoding="utf-8")
    (bundle / "verify-receipts.json").write_text(json.dumps({
        "read-restore": {"exit": None, "signal": "skipped"},
        "proto": {"exit": 0, "signal": "passed"},
    }), encoding="utf-8")
    receipts_file = tmp_path / "verify-receipts.json"
    out = _run_stage_step(workspace, bundle, receipts_file)
    assert out.returncode == 0, out.stderr
    assert "skipped" in out.stdout, f"no warning for skipped-with-log: {out.stdout}"
    remaining = sorted(p.name for p in (workspace / "bot" / "receipts").glob("*.log"))
    assert remaining == [], f"skipped instrument's log was not pruned: {remaining}"


def test_stage_step_warns_and_prunes_log_with_no_receipt(tmp_path):
    """A log with no receipt at all is unknown evidence; it must warn and prune,
    not re-enter the ledger silently."""
    workspace = tmp_path / "ws"
    _seed_bot_package(workspace)
    (workspace / "bot" / "receipts").mkdir(parents=True)
    bundle = tmp_path / "bundle"
    (bundle / "logs").mkdir(parents=True)
    (bundle / "logs" / "mystery.log").write_text("who knows\n", encoding="utf-8")
    (bundle / "verify-receipts.json").write_text(json.dumps({
        "proto": {"exit": 0, "signal": "passed"},
    }), encoding="utf-8")
    receipts_file = tmp_path / "verify-receipts.json"
    out = _run_stage_step(workspace, bundle, receipts_file)
    assert out.returncode == 0, out.stderr
    assert "no receipt" in out.stdout, f"no warning for unknown log: {out.stdout}"
    remaining = sorted(p.name for p in (workspace / "bot" / "receipts").glob("*.log"))
    assert remaining == [], f"unknown log was not pruned: {remaining}"


def test_stage_step_warns_on_malformed_exit(tmp_path):
    """A receipt whose exit is neither an int nor None is malformed; it must warn,
    not be admitted silently."""
    workspace = tmp_path / "ws"
    _seed_bot_package(workspace)
    (workspace / "bot" / "receipts").mkdir(parents=True)
    bundle = tmp_path / "bundle"
    (bundle / "logs").mkdir(parents=True)
    (bundle / "logs" / "read-restore.log").write_text("output\n", encoding="utf-8")
    (bundle / "verify-receipts.json").write_text(json.dumps({
        "read-restore": {"exit": "weird", "signal": "?"},
    }), encoding="utf-8")
    receipts_file = tmp_path / "verify-receipts.json"
    out = _run_stage_step(workspace, bundle, receipts_file)
    assert out.returncode == 0, out.stderr
    assert "malformed" in out.stdout, f"no warning for malformed exit: {out.stdout}"


def _seed_bot_package(directory: Path) -> None:
    """A real checkout carries the bot package; temp workspaces that run the
    workflow's sync step (which imports backlog_watch) must carry it too."""
    (directory / "bot").mkdir(parents=True, exist_ok=True)
    for mod in ("backlog_watch.py", "operations.py", "decisions.py", "watch_poll.py", "watch_reconciliation.py"):
        src_mod = Path(bw.__file__).parent / mod
        if src_mod.exists():
            shutil.copy2(src_mod, directory / "bot" / mod)


def test_commit_ops_state_prunes_stale_logs_on_pushed_tip(tmp_path):
    """The _commit_ops_state call site must delegate to the single implementation:
    its pushed tip's log set must match the workspace's. An inline duplicate
    without the prune must fail this test (the round-3 failure mode)."""
    origin, root = _ops_fixture(tmp_path)
    ops = root / "_ops_state"
    (ops / "bot" / "receipts").mkdir(parents=True)
    (ops / "bot" / "receipts" / "proto.log").write_text("RUN-N\n", encoding="utf-8")
    (ops / "bot" / "receipts" / "read-restore.log").write_text("RUN-N\n", encoding="utf-8")
    (ops / "bot" / "receipts" / "wasi-case-table.log").write_text("RUN-N\n", encoding="utf-8")
    _gitx("-C", str(ops), "add", "-A", cwd=tmp_path)
    _gitx("-C", str(ops), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "seed stale", cwd=tmp_path)
    _gitx("-C", str(ops), "push", "-q", "origin", "HEAD:ops-state", cwd=tmp_path)
    # The workspace's current run produced only proto.log.
    (root / "bot" / "receipts").mkdir(parents=True, exist_ok=True)
    (root / "bot" / "receipts" / "proto.log").write_text("RUN-N+1\n", encoding="utf-8")
    assert bw._commit_ops_state(root) is True
    tip = _gitx("ls-tree", "-r", "--name-only", "origin/ops-state", "--", "bot/receipts", cwd=ops)
    tip_logs = sorted(p.split("/")[-1] for p in tip.stdout.splitlines() if p.endswith(".log"))
    assert tip_logs == ["proto.log"], f"stale logs survived _commit_ops_state to the pushed tip: {tip_logs}"


def test_workflow_commit_step_stages_deletions_to_pushed_tip(tmp_path):
    """The workflow's commit step (git add bot/) must stage the sync's deletions:
    the prune only reaches the pushed tip through it. An --ignore-removal mutation
    must fail this test (the live F1 recurrence)."""
    import yaml
    origin = tmp_path / "origin.git"
    _gitx("init", "-q", "--bare", str(origin), cwd=tmp_path)
    workspace = tmp_path / "ws"
    _seed_bot_package(workspace)
    (workspace / "bot" / "receipts").mkdir(parents=True)
    (workspace / "bot" / "state.json").write_text("{}", encoding="utf-8")
    (workspace / "bot" / "batch-state.json").write_text("{}", encoding="utf-8")
    (workspace / "bot" / "receipts" / "proto.log").write_text("RUN-N+1\n", encoding="utf-8")
    _gitx("clone", "-q", str(origin), str(workspace / "_ops_state"), cwd=tmp_path)
    ops = workspace / "_ops_state"
    (ops / "bot" / "receipts").mkdir(parents=True)
    (ops / "bot" / "receipts" / "proto.log").write_text("RUN-N\n", encoding="utf-8")
    (ops / "bot" / "receipts" / "read-restore.log").write_text("RUN-N\n", encoding="utf-8")
    (ops / "bot" / "receipts" / "wasi-case-table.log").write_text("RUN-N\n", encoding="utf-8")
    _gitx("-C", str(ops), "add", "-A", cwd=tmp_path)
    _gitx("-C", str(ops), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "seed", cwd=tmp_path)
    _gitx("-C", str(ops), "push", "-q", "origin", "HEAD:ops-state", cwd=tmp_path)
    doc = yaml.safe_load((Path(bw.ROOT) / ".github" / "workflows" / "backlog-watch.yml").read_text(encoding="utf-8"))
    steps = doc["jobs"]["watch"]["steps"]
    sync = next(s for s in steps if s.get("name") == "Sync ledger artifacts into the ops-state checkout")
    commit = next(s for s in steps if s.get("name") == "Commit ledger to ops-state (main stays clean)")
    out = _workflow(sync["run"], cwd=workspace)
    assert out.returncode == 0, out.stderr
    out = _workflow(commit["run"], cwd=workspace)
    assert out.returncode == 0, out.stderr
    tip = _gitx("ls-tree", "-r", "--name-only", "origin/ops-state", "--", "bot/receipts", cwd=ops)
    tip_logs = sorted(p.split("/")[-1] for p in tip.stdout.splitlines() if p.endswith(".log"))
    assert tip_logs == ["proto.log"], f"stale logs survived the workflow commit step: {tip_logs}"


def test_sync_prunes_ledger_logs_when_workspace_receipts_absent(tmp_path):
    """The ledger's log set must match the workspace's even when the workspace has
    no receipts dir at all: the prune runs unconditionally."""
    workspace = tmp_path / "ws"
    (workspace / "bot").mkdir(parents=True)
    (workspace / "bot" / "state.json").write_text("{}", encoding="utf-8")
    (workspace / "bot" / "batch-state.json").write_text("{}", encoding="utf-8")
    (workspace / "_ops_state" / "bot" / "receipts").mkdir(parents=True)
    (workspace / "_ops_state" / "bot" / "receipts" / "stale.log").write_text("RUN-N\n", encoding="utf-8")
    bw.sync_ledger_artifacts(workspace, workspace / "_ops_state" / "bot")
    ledger_logs = sorted(p.name for p in (workspace / "_ops_state" / "bot" / "receipts").glob("*.log"))
    assert ledger_logs == [], f"stale logs survived with no workspace receipts dir: {ledger_logs}"


def test_stage_step_warns_on_non_object_receipt(tmp_path):
    """A receipt that is not an object must warn on stdout like every other warning."""
    workspace = tmp_path / "ws"
    _seed_bot_package(workspace)
    (workspace / "bot" / "receipts").mkdir(parents=True)
    bundle = tmp_path / "bundle"
    (bundle / "logs").mkdir(parents=True)
    (bundle / "verify-receipts.json").write_text(json.dumps({
        "proto": "not-an-object",
    }), encoding="utf-8")
    receipts_file = tmp_path / "verify-receipts.json"
    out = _run_stage_step(workspace, bundle, receipts_file)
    assert out.returncode == 0, out.stderr
    assert "not an object" in out.stdout, f"no warning on stdout: {out.stdout!r} {out.stderr!r}"


def test_stage_verify_bundle_stages_logs(tmp_path):
    """The producer-side single implementation stages the receipts and logs into
    the upload bundle; a copy failure fails loudly."""
    receipts_file = tmp_path / "verify-receipts.json"
    receipts_file.write_text('{"proto": {"exit": 0}}', encoding="utf-8")
    receipts_dir = tmp_path / "bot" / "receipts"
    receipts_dir.mkdir(parents=True)
    (receipts_dir / "proto.log").write_text("output\n", encoding="utf-8")
    bundle = tmp_path / "bundle"
    bw.stage_verify_bundle(receipts_file, bundle, receipts_dir)
    assert (bundle / "verify-receipts.json").read_text(encoding="utf-8") == '{"proto": {"exit": 0}}'
    assert (bundle / "logs" / "proto.log").read_text(encoding="utf-8") == "output\n"


def test_stage_verify_bundle_no_logs_is_ok(tmp_path):
    """All instruments skipped: no logs to stage, no failure."""
    receipts_file = tmp_path / "verify-receipts.json"
    receipts_file.write_text('{"proto": {"exit": null}}', encoding="utf-8")
    receipts_dir = tmp_path / "bot" / "receipts"
    receipts_dir.mkdir(parents=True)
    bundle = tmp_path / "bundle"
    bw.stage_verify_bundle(receipts_file, bundle, receipts_dir)
    assert sorted(p.name for p in (bundle / "logs").glob("*.log")) == []


def test_stage_verify_bundle_fails_loudly_on_directory_log(tmp_path):
    """A non-regular instrument log must fail the staging, never be dropped."""
    receipts_file = tmp_path / "verify-receipts.json"
    receipts_file.write_text('{"proto": {"exit": 0}}', encoding="utf-8")
    receipts_dir = tmp_path / "bot" / "receipts"
    receipts_dir.mkdir(parents=True)
    (receipts_dir / "proto.log").mkdir()
    bundle = tmp_path / "bundle"
    try:
        bw.stage_verify_bundle(receipts_file, bundle, receipts_dir)
        raise AssertionError("directory log did not fail loudly")
    except RuntimeError as exc:
        assert "not a regular file" in str(exc)


def test_stage_verify_bundle_step_executes(tmp_path):
    """The producer call site is executed: the real 'Stage verify bundle' step's
    run string (paths substituted) stages the receipts and logs into the bundle."""
    import yaml
    workspace = tmp_path / "ws"
    _seed_bot_package(workspace)
    (workspace / "bot" / "receipts").mkdir(parents=True)
    (workspace / "bot" / "receipts" / "proto.log").write_text("output\n", encoding="utf-8")
    receipts_file = tmp_path / "verify-receipts.json"
    receipts_file.write_text('{"proto": {"exit": 0}}', encoding="utf-8")
    bundle = tmp_path / "bundle"
    doc = yaml.safe_load((Path(bw.ROOT) / ".github" / "workflows" / "backlog-watch.yml").read_text(encoding="utf-8"))
    verify_steps = doc["jobs"]["verify"]["steps"]
    step = next(s for s in verify_steps if s.get("name") == "Stage verify bundle")
    out = _run_staging(step["run"], workspace, bundle, receipts_file)
    assert out.returncode == 0, out.stderr
    assert (bundle / "verify-receipts.json").read_text(encoding="utf-8") == '{"proto": {"exit": 0}}'
    assert (bundle / "logs" / "proto.log").read_text(encoding="utf-8") == "output\n"


def test_replay_does_not_advance_poll_continuity(monkeypatch, tmp_path):
    """A replay is a diagnostic: it must not refresh last_event_poll_day NOR persist the live ETag."""
    env = _setup_offline_main(monkeypatch, tmp_path, state_data={
        "seen_event_ids": ["ancient-1"], "last_event_poll_day": "2020-01-01", "etag": '"etag-1"',
    })
    replay = tmp_path / "replay.json"
    replay.write_text(json.dumps([{"id": "new-1", "type": "IssuesEvent", "payload": {
        "action": "closed", "issue": {"number": 54572, "title": "t"}}}]))
    # The live poll inside a replay run returns a MOVED stream (fresh etag + a real
    # event the replay discards); the stored etag must not drift to it.
    real_event = {"id": "real-9", "type": "IssuesEvent", "payload": {
        "action": "opened", "issue": {"number": 54572, "title": "t"}}}
    monkeypatch.setattr(bw, "conditional_events", lambda etag, *_: (200, '"etag-2"', [real_event]))
    monkeypatch.setattr(bw, "snapshot_issue", lambda number: dict(
        json.loads(env["state_path"].read_text())["items"]["54572"], state="closed"))
    monkeypatch.setattr(bw, "_newest_bot_post", lambda number: "")
    out = env["root"] / "bot" / "outbox"
    assert bw.main(["--state", str(env["state_path"]), "--out", str(out), "--no-issue",
                    "--replay-events", str(replay)]) == 0
    saved = json.loads(env["state_path"].read_text())
    assert saved["last_event_poll_day"] == "2020-01-01"
    assert saved["etag"] == '"etag-1"'
    assert "real-9" not in saved["seen_event_ids"]


def test_304_after_retention_length_outage_flags_once_then_advances(monkeypatch, tmp_path):
    """A 304 cannot disprove events that arrived and expired during a >=89-day outage."""
    import datetime as dt
    today = dt.datetime.now(dt.timezone.utc).date()
    for days_ago, expect_gap in ((100, True), (8, False), (None, False)):
        # days_ago=None: pre-token legacy state is the documented upgrade-window
        # exception — continuity tracking starts when the token first appears.
        last = (today - dt.timedelta(days=days_ago)).isoformat() if days_ago is not None else None
        env = _setup_offline_main(monkeypatch, tmp_path / f"d{days_ago}", state_data={
            "seen_event_ids": ["ancient-1"], **({"last_event_poll_day": last} if last else {}),
        })
        monkeypatch.setattr(bw, "conditional_events", lambda etag, *_: (304, etag, []))
        monkeypatch.setattr(bw, "snapshot_issue", lambda number, _env=env: dict(
            json.loads(_env["state_path"].read_text())["items"]["54572"]))
        monkeypatch.setattr(bw, "_newest_bot_post", lambda number: "")
        out = env["root"] / "bot" / "outbox"
        assert bw.main(["--state", str(env["state_path"]), "--out", str(out), "--no-issue"]) == 0
        digest_path = out / "latest.json"
        if expect_gap:
            digest = json.loads(digest_path.read_text())
            assert [c for c in digest["changes"] if c["type"] == "event_gap"], f"days={days_ago}"
        else:
            assert not digest_path.exists() or not [
                c for c in json.loads(digest_path.read_text())["changes"] if c["type"] == "event_gap"
            ]
        saved = json.loads(env["state_path"].read_text())
        assert saved["last_event_poll_day"] == today.isoformat()


def test_two_distinct_outages_each_flag_despite_unchanged_seen_set(monkeypatch, tmp_path):
    """The gap identity carries the outage's last-poll day, so outage 2 is not deduped away."""
    import datetime as dt
    today = dt.datetime.now(dt.timezone.utc).date()
    env = _setup_offline_main(monkeypatch, tmp_path, state_data={
        "seen_event_ids": ["ancient-1"],
        "last_event_poll_day": (today - dt.timedelta(days=200)).isoformat(),
    })
    monkeypatch.setattr(bw, "conditional_events", lambda etag, *_: (304, etag, []))
    monkeypatch.setattr(bw, "snapshot_issue", lambda number: dict(
        json.loads(env["state_path"].read_text())["items"]["54572"]))
    monkeypatch.setattr(bw, "_newest_bot_post", lambda number: "")
    out = env["root"] / "bot" / "outbox"
    args = ["--state", str(env["state_path"]), "--out", str(out), "--no-issue"]
    assert bw.main(args) == 0
    first = json.loads((out / "latest.json").read_text())
    first_gap = [c for c in first["changes"] if c["type"] == "event_gap"][0]
    assert first_gap["since_poll"] == (today - dt.timedelta(days=200)).isoformat()
    # A DISTINCT second outage: its last-poll day is the first outage's flag day,
    # wound back 100 days — different evidence, so a different warning identity.
    state = json.loads(env["state_path"].read_text())
    state["last_event_poll_day"] = (today - dt.timedelta(days=100)).isoformat()
    env["state_path"].write_text(json.dumps(state))
    assert bw.main(args) == 0
    second = json.loads((out / "latest.json").read_text())
    second_gap = [c for c in second["changes"] if c["type"] == "event_gap"][0]
    assert bw.change_fingerprint(first_gap, json.loads(env["state_path"].read_text())["items"]) != \
        bw.change_fingerprint(second_gap, json.loads(env["state_path"].read_text())["items"])


def test_200_with_overlap_after_retention_outage_still_flags(monkeypatch, tmp_path):
    """Overlap does not disprove expired intervening events when the outage spans retention."""
    import datetime as dt
    poll = bw.conditional_events  # save the real one BEFORE the fixture mocks it
    today = dt.datetime.now(dt.timezone.utc).date()
    env = _setup_offline_main(monkeypatch, tmp_path, state_data={
        "seen_event_ids": ["still-there"],
        "last_event_poll_day": (today - dt.timedelta(days=100)).isoformat(),
    })
    rows = [{"id": "still-there", "type": "WatchEvent"}]

    def api(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 0, 'HTTP/2 200 OK\nETag: "e"\n\n' + json.dumps(rows), "")

    monkeypatch.setattr(bw, "conditional_events", poll)
    monkeypatch.setattr(bw.subprocess, "run", api)
    monkeypatch.setattr(bw, "snapshot_issue", lambda number: dict(
        json.loads(env["state_path"].read_text())["items"]["54572"]))
    out = env["root"] / "bot" / "outbox"
    assert bw.main(["--state", str(env["state_path"]), "--out", str(out), "--no-issue"]) == 0
    digest = json.loads((out / "latest.json").read_text())
    assert [c for c in digest["changes"] if c["type"] == "event_gap"]


def test_packet_parse_owner_only_valid_actions():
    comments = _cmts(
        (1, "c0wb0yp0tat0", "/packet 54572 approve\n/packet 72269 stack"),
        (2, "someone-else", "/packet 116673 approve"),
        (3, "c0wb0yp0tat0", "/packet nope approve\n/packet 9999 bogus\nplain text"),
    )
    out = bw.parse_packet_comments(comments)
    assert out == [
        {"number": 54572, "action": "approve", "comment_id": 1},
        {"number": 72269, "action": "stack", "comment_id": 1},
    ]


def test_packet_scan_consumed_ids_filtered(monkeypatch, tmp_path):
    st = tmp_path / "batch-state.json"
    st.write_text(json.dumps({"batches": {"9": {"packets": [54572]}}}), encoding="utf-8")
    monkeypatch.setattr(bw, "_comments_all", lambda repo, number: _cmts((77, "c0wb0yp0tat0", "/packet 54572 approve")))
    assert bw.scan_packets(st, set()) == [
        {"number": 54572, "action": "approve", "comment_id": 77, "batch_issue": 9, "command_index": 0}
    ]
    assert bw.scan_packets(st, {77}) == []



def test_packet_crash_after_post_does_not_duplicate(monkeypatch, tmp_path):
    """Post landed but the process died before the durable write: no second post."""
    comments = {9: _cmts((911, "c0wb0yp0tat0", "/packet 54572 approve"))}
    batch_state = {"batches": {"9": {"packets": [54572]}}, "processed": {}}
    env = _setup_offline_main(monkeypatch, tmp_path,
                              batch_comments=comments, batch_state=batch_state)
    args = ["backlog_watch.py", "--state", str(env["state_path"]), "--out",
            str(env["root"] / "bot" / "outbox"), "--packets", "--no-issue"]

    def post_then_crash(num, body):
        env["posted_private"].append((num, body))
        raise RuntimeError("simulated crash after post")

    monkeypatch.setattr(bw, "comment_issue", post_then_crash)
    with pytest.raises(RuntimeError, match="simulated crash after post"):
        _run_main(args)
    assert len(env["posted_private"]) == 1
    # The confirmation comment now exists upstream; the retry must observe it
    # and promote (pending receipt -> posted) instead of re-posting.
    comments[9].append({"id": 1000, "user": {"login": "c0wb0yp0tat0"},
                        "body": env["posted_private"][0][1]})
    assert _run_main(args) == 0
    assert len(env["posted_private"]) == 1, "confirmation duplicated after crash"
    bst = json.loads(env["batch_state_path"].read_text())
    assert bst["processed"]["54572"]["packet_comment_ids"] == [911]


def test_packet_cold_retry_reconciles_each_command_without_receipt(monkeypatch, tmp_path):
    comments = {9: _cmts((911, "c0wb0yp0tat0", "/packet 54572 approve\n/packet 72269 hold"))}
    env = _setup_offline_main(monkeypatch, tmp_path, batch_comments=comments,
                              batch_state={"batches": {"9": {"packets": [54572, 72269]}}, "processed": {}})
    args = ["backlog_watch.py", "--state", str(env["state_path"]), "--out",
            str(env["root"] / "bot" / "outbox"), "--packets", "--no-issue"]

    def post_then_crash(num, body):
        env["posted_private"].append((num, body))
        raise RuntimeError("cold runner crash")

    monkeypatch.setattr(bw, "comment_issue", post_then_crash)
    with pytest.raises(RuntimeError, match="cold runner"):
        _run_main(args)
    comments[9].append({"id": 1000, "user": {"login": "github-actions[bot]"}, "body": env["posted_private"][0][1]})
    for path in env["receipts_dir"].glob("packet-confirmation-*.json"):
        path.unlink()
    monkeypatch.setattr(bw, "comment_issue", lambda num, body: env["posted_private"].append((num, body)))
    assert _run_main(args) == 0
    assert len(env["posted_private"]) == 2
    assert "/packet 72269 hold" in env["posted_private"][1][1]
    assert len(list(env["receipts_dir"].glob("packet-confirmation-*.json"))) == 2
    processed = json.loads(env["batch_state_path"].read_text())["processed"]
    assert processed["54572"]["status"] == "approved" and processed["72269"]["status"] == "hold"


@pytest.mark.parametrize("crash_after", [1, 2])
def test_packet_cold_runner_recovers_with_real_ledger_remote(monkeypatch, tmp_path, crash_after):
    import yaml

    root = Path(__file__).resolve().parents[1]
    workflow = yaml.safe_load((root / ".github/workflows/backlog-watch.yml").read_text())
    steps = workflow["jobs"]["watch"]["steps"]

    def script(name):
        return next(s["run"] for s in steps if s.get("name", "").startswith(name))

    def git(directory, *args):
        location = ["--git-dir", str(directory)] if directory.name == "ledger.git" else ["-C", str(directory)]
        return subprocess.check_output(["git", *location, *args], text=True, stderr=subprocess.PIPE).strip()

    remote, seed = tmp_path / "ledger.git", tmp_path / "seed"
    git(tmp_path, "init", "--bare", "--initial-branch=ops-state", str(remote))
    git(tmp_path, "clone", str(remote), str(seed))
    (seed / "bot" / "receipts").mkdir(parents=True)
    state = {"items": {"54572": {"number": 54572, "title": "t", "state": "open", "labels": [],
                                  "updated_at": "2026-12-06T00:00:00Z", "comments": 0}},
             "baseline_at": "2026-12-06", "issue_number": 1, "seen_event_ids": [],
             "watch_numbers": [54572], "last_digest": "existing"}
    bw.write_json(seed / "bot/state.json", state)
    bw.write_json(seed / "bot/batch-state.json", {"batches": {"9": {"packets": [54572, 72269]}}, "processed": {}})
    bw.write_json(seed / "bot/receipts/earlier.json", {"seed": True})
    git(seed, "add", "bot")
    git(seed, "-c", "user.name=test", "-c", "user.email=test@example.invalid", "commit", "-m", "seed")
    git(seed, "push", "origin", "HEAD:ops-state")
    initial = git(remote, "rev-parse", "ops-state")
    comments = {9: _cmts((911, bw.OWNER, "/packet 54572 approve\n/packet 72269 hold"))}
    posts = []
    monkeypatch.setattr(bw, "TRACKED", [54572])
    monkeypatch.setattr(bw, "SEARCHES", [])
    monkeypatch.setattr(bw, "snapshot_issue", lambda n: dict(state["items"][str(n)]))
    monkeypatch.setattr(bw, "conditional_events", lambda etag, *_: (304, etag, []))
    monkeypatch.setattr(bw, "_comments_all", lambda repo, number: list(comments.get(number, [])))

    def post(number, body):
        posts.append(body)
        comments[number].append({"id": 1000 + len(posts), "user": {"login": "github-actions[bot]"}, "body": body})
        if len(posts) == crash_after:
            raise RuntimeError("runner lost after accepted post")

    monkeypatch.setattr(bw, "comment_issue", post)

    def runner(name):
        directory = tmp_path / name
        _seed_bot_package(directory)
        git(directory, "clone", "--branch", "ops-state", str(remote), "_ops_state")
        _workflow(script("Restore state and batch-state"), cwd=directory, check=True)
        monkeypatch.setattr(bw, "ROOT", directory)
        monkeypatch.setattr(bw, "REPORTS_DIR", directory / "bot/reports")
        result = bw.main(["--state", str(directory / "bot/state.json"), "--out",
                          str(directory / "bot/outbox"), "--packets", "--no-issue"])
        assert result == 0
        _workflow(script("Sync ledger artifacts"), cwd=directory, check=True,
                       env={"PYTHONPATH": str(Path(operations.__file__).parent)})
        _workflow(script("Commit ledger to ops-state"), cwd=directory, check=True)

    with pytest.raises(RuntimeError, match="runner lost"):
        runner("interrupted")
    assert git(remote, "rev-parse", "ops-state") == initial
    runner("fresh")
    assert len(posts) == 2
    recovered = git(remote, "rev-parse", "ops-state")
    assert recovered != initial
    batch = json.loads(git(remote, "show", "ops-state:bot/batch-state.json"))["processed"]
    assert batch["54572"]["status"] == "approved" and batch["72269"]["status"] == "hold"
    assert json.loads(git(remote, "show", "ops-state:bot/receipts/earlier.json")) == {"seed": True}
    runner("again")
    assert len(posts) == 2 and git(remote, "rev-parse", "ops-state") == recovered


def test_packet_partial_batch_state_does_not_hide_unfinished_command(monkeypatch, tmp_path):
    comments = {9: _cmts((911, "c0wb0yp0tat0", "/packet 54572 approve\n/packet 72269 hold"))}
    batch = {"batches": {"9": {"packets": [54572, 72269]}},
             "processed": {"54572": {"status": "approved", "packet_comment_id": 911,
                                      "packet_comment_ids": [911]}}}
    first = bw.packet_confirmation_body({"number": 54572, "action": "approve", "comment_id": 911}, "approved")
    comments[9].append({"id": 1000, "user": {"login": "github-actions[bot]"}, "body": first})
    env = _setup_offline_main(monkeypatch, tmp_path, batch_comments=comments, batch_state=batch)
    args = ["backlog_watch.py", "--state", str(env["state_path"]), "--out",
            str(env["root"] / "bot" / "outbox"), "--packets", "--no-issue"]
    assert _run_main(args) == 0
    processed = json.loads(env["batch_state_path"].read_text())["processed"]
    assert processed["54572"]["status"] == "approved"
    assert processed["72269"]["status"] == "hold"
    assert len(env["posted_private"]) == 1 and "/packet 72269 hold" in env["posted_private"][0][1]


def test_packet_repeated_target_commands_recover_independently(monkeypatch, tmp_path):
    comments = {9: _cmts((911, "c0wb0yp0tat0", "/packet 54572 hold\n/packet 54572 approve"))}
    env = _setup_offline_main(monkeypatch, tmp_path, batch_comments=comments,
                              batch_state={"batches": {"9": {"packets": [54572]}}, "processed": {}})
    args = ["backlog_watch.py", "--state", str(env["state_path"]), "--out",
            str(env["root"] / "bot" / "outbox"), "--packets", "--no-issue"]
    def post(number, body):
        env["posted_private"].append((number, body))
        if len(env["posted_private"]) == 2:
            raise RuntimeError("interrupted")
    monkeypatch.setattr(bw, "comment_issue", post)
    with pytest.raises(RuntimeError, match="interrupted"):
        _run_main(args)
    comments[9].extend({"id": 1000 + i, "user": {"login": "github-actions[bot]"}, "body": body}
                       for i, (_, body) in enumerate(env["posted_private"]))
    monkeypatch.setattr(bw, "comment_issue", lambda num, body: env["posted_private"].append((num, body)))
    assert _run_main(args) == 0
    row = json.loads(env["batch_state_path"].read_text())["processed"]["54572"]
    assert row["status"] == "approved"
    assert row["packet_command_ids"] == ["9:911:0:54572", "9:911:1:54572"]
    assert len(env["posted_private"]) == 2
    assert _run_main(args) == 0
    assert len(env["posted_private"]) == 2


def test_packet_ambiguous_legacy_commands_fail_without_posting(monkeypatch, tmp_path):
    comments = {9: _cmts((911, "c0wb0yp0tat0", "/packet 54572 hold\n/packet 54572 approve"))}
    batch = {"batches": {"9": {"packets": [54572]}},
             "processed": {"54572": {"status": "hold", "packet_comment_id": 911, "packet_comment_ids": [911]}}}
    env = _setup_offline_main(monkeypatch, tmp_path, batch_comments=comments, batch_state=batch)
    args = ["backlog_watch.py", "--state", str(env["state_path"]), "--out",
            str(env["root"] / "bot" / "outbox"), "--packets", "--no-issue"]
    with pytest.raises(RuntimeError, match="ambiguous legacy"):
        _run_main(args)
    assert env["posted_private"] == []


def test_packet_old_marked_confirmation_is_recovered_when_unique(monkeypatch, tmp_path):
    comments = {9: _cmts((911, "c0wb0yp0tat0", "/packet 54572 approve"))}
    old = bw.packet_confirmation_body({"number": 54572, "action": "approve", "comment_id": 911}, "approved")
    comments[9].append({"id": 1000, "user": {"login": "github-actions[bot]"}, "body": old})
    env = _setup_offline_main(monkeypatch, tmp_path, batch_comments=comments,
                              batch_state={"batches": {"9": {"packets": [54572]}}, "processed": {}})
    args = ["backlog_watch.py", "--state", str(env["state_path"]), "--out",
            str(env["root"] / "bot" / "outbox"), "--packets", "--no-issue"]
    assert _run_main(args) == 0
    assert env["posted_private"] == []
    row = json.loads(env["batch_state_path"].read_text())["processed"]["54572"]
    assert row["packet_command_ids"] == ["9:911:0:54572"]


def test_packet_late_recovery_preserves_newer_status(monkeypatch, tmp_path):
    comments = {9: _cmts((911, "c0wb0yp0tat0", "/packet 54572 hold\n/packet 72269 stack"),
                         (912, "c0wb0yp0tat0", "/packet 72269 approve"))}
    batch = {"batches": {"9": {"packets": [54572, 72269]}},
             "processed": {"54572": {"status": "hold", "packet_comment_id": 911, "packet_comment_ids": [911]},
                           "72269": {"status": "approved", "packet_comment_id": 912, "packet_comment_ids": [912]}}}
    env = _setup_offline_main(monkeypatch, tmp_path, batch_comments=comments, batch_state=batch)
    args = ["backlog_watch.py", "--state", str(env["state_path"]), "--out",
            str(env["root"] / "bot" / "outbox"), "--packets", "--no-issue"]
    assert _run_main(args) == 0
    row = json.loads(env["batch_state_path"].read_text())["processed"]["72269"]
    assert row["status"] == "approved" and row["packet_comment_id"] == 912
    assert "9:911:1:72269" in row["packet_command_ids"]


def test_packet_confirmation_rejects_another_authors_copy(monkeypatch):
    packet = {"number": 54572, "action": "approve", "comment_id": 911}
    body = bw.packet_confirmation_body(packet, "approved")
    monkeypatch.setattr(bw, "_comments_all", lambda *args: [{"user": {"login": "unrelated"}, "body": body}])
    assert not bw.packet_confirmation_exists(9, body)
    monkeypatch.setattr(bw, "_comments_all", lambda *args: [{"user": {"login": "github-actions[bot]"}, "body": body}])
    assert bw.packet_confirmation_exists(9, body)
    newer = bw.packet_confirmation_body({**packet, "comment_id": 912}, "approved")
    assert not bw.packet_confirmation_exists(9, newer)


def test_packet_older_verb_does_not_replay_over_newer(monkeypatch, tmp_path):
    """Append-only consumed ids: a cache miss must not re-emit /approve over /hold."""
    comments = {9: _cmts(
        (900, "c0wb0yp0tat0", "/packet 54572 approve"),
        (901, "c0wb0yp0tat0", "/packet 54572 hold"),
    )}
    batch_state = {"batches": {"9": {"packets": [54572]}},
                   "processed": {"54572": {"packet_comment_id": 901,
                                           "packet_comment_ids": [900, 901],
                                           "status": "hold",
                                           "decided_at": "2026-12-07T00:00:00Z",
                                           "decided_by": "c0wb0yp0tat0"}}}
    env = _setup_offline_main(monkeypatch, tmp_path,
                              batch_comments=comments, batch_state=batch_state,
                              state_data={"consumed_packet_ids": []})
    args = ["backlog_watch.py", "--state", str(env["state_path"]), "--out",
            str(env["root"] / "bot" / "outbox"), "--packets", "--no-issue"]
    assert _run_main(args) == 0
    assert env["posted_private"] == [], "older verb replayed over the newer decision"
    bst = json.loads(env["batch_state_path"].read_text())
    assert bst["processed"]["54572"]["status"] == "hold"
    assert bst["processed"]["54572"]["packet_comment_ids"] == [900, 901]


def test_packet_append_only_ids_recorded(monkeypatch, tmp_path):
    comments = {9: _cmts((910, "c0wb0yp0tat0", "/packet 54572 approve"))}
    batch_state = {"batches": {"9": {"packets": [54572]}}, "processed": {}}
    env = _setup_offline_main(monkeypatch, tmp_path,
                              batch_comments=comments, batch_state=batch_state)
    args = ["backlog_watch.py", "--state", str(env["state_path"]), "--out",
            str(env["root"] / "bot" / "outbox"), "--packets", "--no-issue"]
    assert _run_main(args) == 0
    assert env["posted_private"] and env["posted_private"][0][1].startswith("✅ `/packet 54572 approve`")
    bst = json.loads(env["batch_state_path"].read_text())
    proc = bst["processed"]["54572"]
    assert proc["status"] == "approved"
    assert proc["packet_comment_id"] == 910
    assert proc["packet_comment_ids"] == [910]
    # Reading committed ids from a fresh process image suppresses the comment.
    assert bw.load_committed_packet_ids(env["batch_state_path"]) == {910}
    assert bw.scan_packets(env["batch_state_path"], set()) == []


def test_packet_scan_ignores_unrecorded_issues(monkeypatch, tmp_path):
    st = tmp_path / "batch-state.json"
    st.write_text(json.dumps({"batches": {}}), encoding="utf-8")
    monkeypatch.setattr(bw, "_comments_all", lambda repo, number: _cmts((77, "c0wb0yp0tat0", "/packet 54572 approve")))
    assert bw.scan_packets(st, set()) == []


def test_approval_scan_consumed_filter(monkeypatch):
    monkeypatch.setattr(
        bw, "_comments_all",
        lambda repo, number: _cmts(
            (11, "c0wb0yp0tat0", "/approve 141876\nfirst body"),
            (12, "c0wb0yp0tat0", "/approve 54572\nsome comment body"),
        ),
    )
    out = bw.scan_approvals(1, {11})
    assert [a["number"] for a in out] == [54572]
    assert out[0]["action"] == "comment"


def test_diff_detects_same_count_comment_churn():
    base = {"number": 1, "state": "open", "labels": [], "comments": 2,
            "last_comment_id": 100, "updated_at": "a", "title": "t",
            "last_comment_user": "u", "last_comment_preview": "p"}
    prev = {"1": dict(base)}
    curr = {"1": {**base, "last_comment_id": 101}}  # same count, new last comment
    changes = bw.diff(prev, curr)
    assert any(c["type"] == "comments" for c in changes)


def test_diff_unchanged_is_silent():
    base = {"number": 1, "state": "open", "labels": [], "comments": 2,
            "last_comment_id": 100, "updated_at": "a", "title": "t",
            "last_comment_user": "u", "last_comment_preview": "p"}
    assert bw.diff({"1": dict(base)}, {"1": copy.deepcopy(base)}) == []


def test_batch_reuse_identical_packet_set():
    state = {"batches": {"9": {"packets": [1, 2], "open": True}}}
    assert bp.find_reusable_batch(state, [1, 2]) == 9
    assert bp.find_reusable_batch(state, [1, 3]) is None
    assert bp.find_reusable_batch({}, [1, 2]) is None


def test_fenced_code_quotes_and_inline_backticks_never_parse_as_commands(monkeypatch):
    # A comment quoting /approve or /packet inside fenced blocks, blockquotes,
    # or inline backticks must never be consumed.
    comments = _cmts(
        (55, "c0wb0yp0tat0", "Example:\n```\n/approve 141876\n/packet 54572 approve\n```\nNothing here."),
        (56, "c0wb0yp0tat0", "Tilde fence:\n~~~\n/approve 141876 comment\n/packet 54572 stack\n~~~\nDone."),
        (57, "c0wb0yp0tat0", "Unclosed fence:\n```markdown\n/approve 141876\n/packet 54572 hold"),
        (58, "c0wb0yp0tat0", "> /approve 141876\n>> /packet 54572 approve\n  > /approve 54572 comment"),
        (
            59,
            "c0wb0yp0tat0",
            "\n".join([
                "`/approve 123`",
                "`/packet 123 approve`",
                "Use `/packet 123 approve` to confirm",
                "Run `/approve 123 comment` when ready",
                "/approve `123`",
                "/packet 123 `approve`",
            ]),
        ),
    )
    monkeypatch.setattr(bw, "_comments_all", lambda repo, number: comments)
    assert bw.scan_approvals(1, set()) == []
    assert bw.parse_packet_comments(comments) == []


def test_parser_rejects_trailing_junk_prefix_collisions_and_invalid_numbers(monkeypatch):
    bad_comments = _cmts(
        (60, "c0wb0yp0tat0", "\n".join([
            "/packets 54572 approve",
            "/packet 123 approve extra",
            "/packet 54572 approve extra",
            "/packet 54572 approve # comment",
            "/packet -5 approve",
            "/packet 0 approve",
            "/packet +5 approve",
            "/packet 54572",
            "/packet 54572 bogus",
            "/approved 54572",
            "/approve 123 now please",
            "/approve 54572 bogus",
            "/approve 54572 comment trailing junk",
            "/approve 54572 some comment body",
            "/approve -5",
            "/approve 0",
            "/approve +5",
            "/approve",
        ])),
    )
    monkeypatch.setattr(bw, "_comments_all", lambda repo, number: bad_comments)
    assert bw.scan_approvals(1, set()) == []
    assert bw.parse_packet_comments(bad_comments) == []


def test_extract_approval_body_preserves_fenced_code_and_quotes():
    raw = (
        "/approve 54572 comment\n"
        "Here is the verified fix:\n\n"
        "```python\n"
        "/approve 99999\n"
        "def guard():\n"
        "    return True\n"
        "```\n\n"
        "> Quoted upstream context\n"
    )
    extracted = bw._extract_approval_body(raw)
    assert extracted.startswith("Here is the verified fix:")
    assert "```python\n/approve 99999\ndef guard():\n    return True\n```" in extracted
    assert "> Quoted upstream context" in extracted
    assert "/approve 54572 comment" not in extracted


def test_canonical_decision_enum_shared_by_watch_and_prep():
    assert bw.PACKET_ACTION_TO_STATUS is decisions.PACKET_ACTION_TO_STATUS
    assert bw.PACKET_ACTIONS is decisions.PACKET_ACTIONS
    assert {s.value for s in decisions.PacketStatus} == {"approved", "stack", "hold", "prepared"}
    assert decisions.PACKET_ACTION_TO_STATUS["approve"] == decisions.PacketStatus.APPROVED == "approved"
    assert decisions.PACKET_ACTION_TO_STATUS["stack"] == decisions.PacketStatus.STACK == "stack"
    assert decisions.PACKET_ACTION_TO_STATUS["hold"] == decisions.PacketStatus.HOLD == "hold"
    assert bp.is_decided("approved") is True
    assert bp.is_decided("approve") is True  # legacy alias recognized as decided
    assert bp.is_decided("stack") is True
    assert bp.is_decided("hold") is True
    assert bp.is_decided("prepared") is False
    assert bp.is_decided(None) is False
    assert decisions.normalize_packet_status("approve") == "approved"
    assert decisions.normalize_packet_status(" APPROVE ") == "approved"
    assert decisions.normalize_packet_status("approved") == "approved"
    assert decisions.normalize_packet_status("stack") == "stack"
    assert decisions.normalize_packet_status("hold") == "hold"
    assert decisions.normalize_packet_status("prepared") == "prepared"


def test_legacy_batch_state_migration_skips_approve_and_preserves_status(monkeypatch, tmp_path):
    """batch_prep must recognize legacy status='approve' as decided and never overwrite it to 'prepared'."""
    batch_state_path = tmp_path / "batch-state.json"
    out_dir = tmp_path / "batches"
    fixture = {
        "batches": {"9": {"packets": [101, 102, 103, 104, 105], "open": True}},
        "processed": {
            "101": {"status": "approve", "decided_at": "2026-12-05T00:00:00Z"},
            "102": {"status": "approved", "decided_at": "2026-12-05T00:00:00Z"},
            "103": {"status": "stack", "decided_at": "2026-12-05T00:00:00Z"},
            "104": {"status": "hold", "decided_at": "2026-12-05T00:00:00Z"},
            "105": {"status": "prepared", "prepared_at": "2026-12-05T00:00:00Z"},
        },
    }
    batch_state_path.write_text(json.dumps(fixture, indent=2), encoding="utf-8")

    # Verify normalized status + is_decided across all canonical and legacy values.
    loaded = json.loads(batch_state_path.read_text(encoding="utf-8"))
    assert decisions.normalize_packet_status(loaded["processed"]["101"]["status"]) == "approved"
    assert bp.is_decided(loaded["processed"]["101"]["status"]) is True
    assert bp.is_decided(loaded["processed"]["102"]["status"]) is True
    assert bp.is_decided(loaded["processed"]["103"]["status"]) is True
    assert bp.is_decided(loaded["processed"]["104"]["status"]) is True
    assert bp.is_decided(loaded["processed"]["105"]["status"]) is False

    fetched: list[int] = []

    def fake_fetch_issue(num: int) -> dict:
        fetched.append(num)
        return {
            "number": num,
            "kind": "issue",
            "priority": "P2",
            "needs_decision": False,
            "is_feature": False,
            "title": f"Issue {num}",
            "state": "open",
            "labels": ["tool/memory"],
            "created_at": "2026-12-06T00:00:00Z",
            "updated_at": "2026-12-06T00:00:00Z",
            "author": "alice",
            "body": "## Steps to reproduce\n1. run",
            "comment_count": 0,
            "last_comment": "",
            "last_comment_user": "",
            "html_url": f"https://github.com/NousResearch/hermes-agent/issues/{num}",
        }

    monkeypatch.setattr(bp, "STATE_PATH", batch_state_path)
    monkeypatch.setattr(bp, "BATCHES_DIR", out_dir)
    monkeypatch.setattr(bp, "fetch_issue", fake_fetch_issue)
    monkeypatch.setattr(
        bp.subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess(a[0], 0, stdout="", stderr=""),
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["batch_prep.py", "--numbers", "101", "102", "103", "104", "105", "--out", str(out_dir), "--no-issue"],
    )
    rc = bp.main()
    assert rc == 0
    # Only the undecided 'prepared' item (#105) was re-fetched; legacy 'approve' (#101) was skipped.
    assert fetched == [105]
    after = json.loads(batch_state_path.read_text(encoding="utf-8"))
    assert after["processed"]["101"]["status"] == "approve"
    assert after["processed"]["102"]["status"] == "approved"
    assert after["processed"]["103"]["status"] == "stack"
    assert after["processed"]["104"]["status"] == "hold"
    assert after["processed"]["105"]["status"] == "prepared"


def test_packet_decision_writes_canonical_status(monkeypatch, tmp_path):
    env = _setup_offline_main(
        monkeypatch,
        tmp_path,
        batch_comments={9: _cmts((99, "c0wb0yp0tat0", "/packet 54572 approve"))},
        batch_state={"batches": {"9": {"packets": [54572]}}, "processed": {}},
    )
    monkeypatch.setenv("LEG_B", "0")
    rc = bw.main(["--state", str(env["state_path"]), "--out", str(env["root"] / "bot" / "outbox"), "--approve", "--no-issue"])
    assert rc == 0
    bst = json.loads(env["batch_state_path"].read_text(encoding="utf-8"))
    assert bst["processed"]["54572"]["status"] == "approved"
    assert bst["processed"]["54572"]["packet_comment_id"] == 99
    assert bst["processed"]["54572"]["packet_comment_ids"] == [99]
    assert env["posted_private"] == [
        (9, "✅ `/packet 54572 approve` — recorded (status: **approved**).\n\n<!-- packet-confirmation:99:54572:approve:0 -->")
    ]


def test_leg_b_enabled_env_matrix(monkeypatch):
    monkeypatch.delenv("LEG_B", raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    assert bw._leg_b_enabled()[0] is True

    for val in ("0", "false", "FALSE", "no", "off"):
        monkeypatch.setenv("LEG_B", val)
        ok, reason = bw._leg_b_enabled()
        assert ok is False
        assert "LEG_B=" in reason

    monkeypatch.delenv("LEG_B", raising=False)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    ok, reason = bw._leg_b_enabled()
    assert ok is False
    assert "GITHUB_TOKEN" in reason

    monkeypatch.setenv("LEG_B", "1")
    assert bw._leg_b_enabled()[0] is True


def test_post_upstream_comment_classifies_credential_errors(monkeypatch):
    for stderr in (
        "gh: Resource not accessible by integration (HTTP 403)",
        "gh: Resource not accessible by personal access token (HTTP 403)",
        "gh: Must have push access to repository (HTTP 403)",
        "gh: Not Found (HTTP 404)",
        "HTTP 403 Forbidden",
    ):
        monkeypatch.setattr(
            subprocess,
            "run",
            lambda *a, _err=stderr, **kw: subprocess.CompletedProcess(a[0], 1, stdout="", stderr=_err),
        )
        with pytest.raises(bw.UpstreamCredentialError):
            bw.post_upstream_comment(54572, "hello")

    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess(a[0], 1, stdout="", stderr="HTTP 502 Bad Gateway"),
    )
    with pytest.raises(RuntimeError) as exc_info:
        bw.post_upstream_comment(54572, "hello")
    assert not isinstance(exc_info.value, bw.UpstreamCredentialError)


@pytest.mark.parametrize(
    "env_vars",
    [
        {"LEG_B": "0", "GITHUB_ACTIONS": ""},
        {"LEG_B": "", "GITHUB_ACTIONS": "true"},
    ],
)
def test_main_approve_skips_leg_b_under_repo_only_env_and_runs_packet_and_saves_state(
    monkeypatch, tmp_path, env_vars
):
    for k, v in env_vars.items():
        if v:
            monkeypatch.setenv(k, v)
        else:
            monkeypatch.delenv(k, raising=False)

    env = _setup_offline_main(
        monkeypatch,
        tmp_path,
        gate_comments=_cmts((201, "c0wb0yp0tat0", "/approve 54572\nUpstream note")),
        batch_comments={9: _cmts((301, "c0wb0yp0tat0", "/packet 54572 stack"))},
        batch_state={"batches": {"9": {"packets": [54572]}}, "processed": {}},
    )

    def boom(*a, **kw):
        raise AssertionError("post_upstream_comment must not be called when Leg B is disabled")

    monkeypatch.setattr(bw, "post_upstream_comment", boom)
    rc = bw.main(["--state", str(env["state_path"]), "--out", str(env["root"] / "bot" / "outbox"), "--approve", "--no-issue"])
    assert rc == 0

    # /approve stays pending (no write-ahead receipt, not marked consumed).
    assert list(env["receipts_dir"].glob("upstream-write-*.json")) == []
    saved = json.loads(env["state_path"].read_text(encoding="utf-8"))
    assert 201 not in saved.get("consumed_approval_ids", [])
    # /packet leg still ran and saved state.
    assert 301 in saved.get("consumed_packet_ids", [])
    bst = json.loads(env["batch_state_path"].read_text(encoding="utf-8"))
    assert bst["processed"]["54572"]["status"] == "stack"
    assert env["posted_private"] == [(9, "✅ `/packet 54572 stack` — recorded (status: **stack**).\n\n<!-- packet-confirmation:301:54572:stack:0 -->")]


def test_main_approve_403_credential_error_cleans_wal_runs_packet_and_saves_state(
    monkeypatch, tmp_path, capsys
):
    monkeypatch.setenv("LEG_B", "1")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    env = _setup_offline_main(
        monkeypatch,
        tmp_path,
        gate_comments=_cmts(
            (201, "c0wb0yp0tat0", "/approve 141876\nFirst note"),
            (202, "c0wb0yp0tat0", "/approve 72269\nSecond note"),
        ),
        batch_comments={9: _cmts((302, "c0wb0yp0tat0", "/packet 54572 hold"))},
        batch_state={"batches": {"9": {"packets": [54572]}}, "processed": {}},
    )

    seen_wal_before_403: list[dict] = []

    def fail_403(number: int, body: str) -> dict:
        wal = env["receipts_dir"] / f"upstream-write-{number}-approval-201.json"
        assert wal.exists(), "write-ahead receipt must exist before upstream POST"
        seen_wal_before_403.append(json.loads(wal.read_text(encoding="utf-8")))
        raise bw.UpstreamCredentialError("HTTP 403 Resource not accessible by integration")

    monkeypatch.setattr(bw, "post_upstream_comment", fail_403)
    rc = bw.main(["--state", str(env["state_path"]), "--out", str(env["root"] / "bot" / "outbox"), "--approve", "--no-issue"])
    assert rc == 0

    out = capsys.readouterr().out
    assert "[approve #141876] upstream write not permitted" in out

    # Write-ahead existed before POST, was cleaned up on 403, and second /approve was not attempted.
    assert len(seen_wal_before_403) == 1
    assert seen_wal_before_403[0]["status"] == "pending"
    assert list(env["receipts_dir"].glob("upstream-write-*.json")) == []

    saved = json.loads(env["state_path"].read_text(encoding="utf-8"))
    assert saved.get("consumed_approval_ids") == []
    assert saved.get("last_digest")
    # /packet leg and save_state still succeeded.
    assert saved.get("consumed_packet_ids") == [302]
    bst = json.loads(env["batch_state_path"].read_text(encoding="utf-8"))
    assert bst["processed"]["54572"]["status"] == "hold"
    assert env["posted_private"] == [(9, "✅ `/packet 54572 hold` — recorded (status: **hold**).\n\n<!-- packet-confirmation:302:54572:hold:0 -->")]


def test_write_ahead_written_before_post_and_updated_on_success(monkeypatch, tmp_path):
    monkeypatch.setenv("LEG_B", "1")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    env = _setup_offline_main(
        monkeypatch,
        tmp_path,
        gate_comments=_cmts((401, "c0wb0yp0tat0", "/approve 54572 comment\nVerified fix:\n```py\npass\n```")),
    )

    wal_path = env["receipts_dir"] / "upstream-write-54572-approval-401.json"
    observed_during_post: dict = {}

    def fake_post(number: int, body: str) -> dict:
        assert number == 54572
        assert "```py\npass\n```" in body
        assert wal_path.exists()
        observed_during_post["wal"] = json.loads(wal_path.read_text(encoding="utf-8"))
        return {
            "id": 999888,
            "url": "https://github.com/NousResearch/hermes-agent/issues/54572#issuecomment-999888",
            "created_at": "2026-12-07T05:00:00Z",
        }

    monkeypatch.setattr(bw, "post_upstream_comment", fake_post)
    rc = bw.main(["--state", str(env["state_path"]), "--out", str(env["root"] / "bot" / "outbox"), "--approve", "--no-issue"])
    assert rc == 0
    assert observed_during_post["wal"]["status"] == "pending"
    assert observed_during_post["wal"]["approval_comment_id"] == 401

    final = json.loads(wal_path.read_text(encoding="utf-8"))
    assert final["status"] == "posted"
    assert final["comment_id"] == 999888
    assert final["approval_comment_id"] == 401
    saved = json.loads(env["state_path"].read_text(encoding="utf-8"))
    assert 401 in saved["consumed_approval_ids"]


def test_write_ahead_preserved_on_ambiguous_failure_blocks_blind_replay(monkeypatch, tmp_path):
    monkeypatch.setenv("LEG_B", "1")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    env = _setup_offline_main(
        monkeypatch,
        tmp_path,
        gate_comments=_cmts((501, "c0wb0yp0tat0", "/approve 54572\nAmbiguous timeout body")),
    )

    calls = {"count": 0}

    def fail_ambiguous(number: int, body: str) -> dict:
        calls["count"] += 1
        raise RuntimeError("HTTP 502 Bad Gateway")

    monkeypatch.setattr(bw, "post_upstream_comment", fail_ambiguous)
    with pytest.raises(RuntimeError, match="502"):
        bw.main(["--state", str(env["state_path"]), "--out", str(env["root"] / "bot" / "outbox"), "--approve", "--no-issue"])
    assert calls["count"] == 1

    # Write-ahead pending receipt stays on disk.
    wal_path = env["receipts_dir"] / "upstream-write-54572-approval-501.json"
    assert wal_path.exists()
    assert json.loads(wal_path.read_text(encoding="utf-8"))["status"] == "pending"

    # Simulate evicted state.json on next run: must refuse to double-post!
    state = json.loads(env["state_path"].read_text(encoding="utf-8"))
    state["consumed_approval_ids"] = []
    env["state_path"].write_text(json.dumps(state), encoding="utf-8")

    rc = bw.main(["--state", str(env["state_path"]), "--out", str(env["root"] / "bot" / "outbox"), "--approve", "--no-issue"])
    assert rc == 0
    assert calls["count"] == 1


def test_durable_idempotency_on_evicted_state_for_approvals_and_packets(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("LEG_B", "1")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    env = _setup_offline_main(
        monkeypatch,
        tmp_path,
        gate_comments=_cmts(
            (601, "c0wb0yp0tat0", "/approve 54572\nAlready posted"),
            (602, "c0wb0yp0tat0", "/approve 72269\nAlready pending"),
        ),
        batch_comments={
            9: _cmts(
                (701, "c0wb0yp0tat0", "/packet 54572 approve"),
                (702, "c0wb0yp0tat0", "/packet 54572 stack"),
            )
        },
        batch_state={
            "batches": {"9": {"packets": [54572]}},
            "processed": {
                "54572": {
                    "status": "stack",
                    "packet_comment_id": 702,
                    "packet_comment_ids": [701, 702],
                }
            },
        },
        state_data={"consumed_approval_ids": [], "consumed_packet_ids": []},
    )
    # Pre-existing committed receipts: one posted, one pending, one malformed (must warn & continue).
    (env["receipts_dir"] / "upstream-write-54572-1234.json").write_text(
        json.dumps({"status": "posted", "approval_comment_id": 601}), encoding="utf-8"
    )
    (env["receipts_dir"] / "upstream-write-72269-approval-602.json").write_text(
        json.dumps({"status": "pending", "approval_comment_id": 602}), encoding="utf-8"
    )
    (env["receipts_dir"] / "upstream-write-corrupt.json").write_text("{not-json", encoding="utf-8")

    monkeypatch.setattr(
        bw, "post_upstream_comment", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("replayed upstream write!"))
    )
    rc = bw.main(["--state", str(env["state_path"]), "--out", str(env["root"] / "bot" / "outbox"), "--approve", "--no-issue"])
    assert rc == 0
    assert env["posted_private"] == []
    err = capsys.readouterr().err
    assert "upstream-write-corrupt.json" in err


def test_packet_override_preserves_history_and_multi_command_comment(monkeypatch, tmp_path):
    monkeypatch.setenv("LEG_B", "0")
    env = _setup_offline_main(
        monkeypatch,
        tmp_path,
        batch_comments={
            9: _cmts(
                (801, "c0wb0yp0tat0", "/packet 54572 hold\n/packet 72269 stack"),
                (802, "c0wb0yp0tat0", "/packet 54572 approve"),
            )
        },
        batch_state={"batches": {"9": {"packets": [54572, 72269]}}, "processed": {}},
    )
    rc = bw.main(["--state", str(env["state_path"]), "--out", str(env["root"] / "bot" / "outbox"), "--approve", "--no-issue"])
    assert rc == 0
    bst = json.loads(env["batch_state_path"].read_text(encoding="utf-8"))
    assert bst["processed"]["54572"]["status"] == "approved"
    assert bst["processed"]["54572"]["packet_comment_id"] == 802
    assert bst["processed"]["54572"]["packet_comment_ids"] == [801, 802]
    assert bst["processed"]["72269"]["status"] == "stack"
    assert bst["processed"]["72269"]["packet_comment_ids"] == [801]
    assert bw.load_committed_packet_ids(env["batch_state_path"]) == {801, 802}


def test_packets_flag_runs_only_repo_local_gate_with_zero_upstream_path(monkeypatch, tmp_path):
    """--packets processes /packet decisions without ever scanning /approve or posting upstream."""
    monkeypatch.setenv("LEG_B", "1")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    env = _setup_offline_main(
        monkeypatch,
        tmp_path,
        gate_comments=_cmts((901, "c0wb0yp0tat0", "/approve 141876\nMust not be touched by --packets")),
        batch_comments={9: _cmts((902, "c0wb0yp0tat0", "/packet 54572 approve"))},
        batch_state={"batches": {"9": {"packets": [54572]}}, "processed": {}},
    )

    monkeypatch.setattr(
        bw, "scan_approvals", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("scan_approvals called under --packets"))
    )
    monkeypatch.setattr(
        bw, "post_upstream_comment", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("upstream write under --packets"))
    )

    rc = bw.main(["--state", str(env["state_path"]), "--out", str(env["root"] / "bot" / "outbox"), "--packets", "--no-issue"])
    assert rc == 0
    bst = json.loads(env["batch_state_path"].read_text(encoding="utf-8"))
    assert bst["processed"]["54572"]["status"] == "approved"
    assert bst["processed"]["54572"]["packet_comment_ids"] == [902]
    assert env["posted_private"] == [(9, "✅ `/packet 54572 approve` — recorded (status: **approved**).\n\n<!-- packet-confirmation:902:54572:approve:0 -->")]


def test_deleted_state_json_packets_replay_emits_zero_duplicate_comments(monkeypatch, tmp_path):
    """Deleting state.json from disk and re-running --packets twice must never duplicate confirmations."""
    env = _setup_offline_main(
        monkeypatch,
        tmp_path,
        batch_comments={9: _cmts((910, "c0wb0yp0tat0", "/packet 54572 approve"))},
        batch_state={"batches": {"9": {"packets": [54572]}}, "processed": {}},
    )
    monkeypatch.setattr(
        bw,
        "snapshot",
        lambda nums: {
            str(n): {
                "number": n, "title": "t", "state": "open", "labels": [],
                "updated_at": "2026-12-06T00:00:00Z", "comments": 0,
                "last_comment_id": None, "last_comment_user": None,
                "last_comment_at": None, "last_comment_preview": "",
            }
            for n in nums
        },
    )

    # First run records the decision and posts one confirmation comment.
    rc1 = bw.main(["--state", str(env["state_path"]), "--out", str(env["root"] / "bot" / "outbox"), "--packets", "--no-issue"])
    assert rc1 == 0
    assert len(env["posted_private"]) == 1

    # Explicitly delete state.json from disk and run --packets twice against batch-state.json.
    env["state_path"].unlink()
    assert not env["state_path"].exists()
    rc2 = bw.main(["--state", str(env["state_path"]), "--out", str(env["root"] / "bot" / "outbox"), "--packets", "--no-issue"])
    assert rc2 == 0

    env["state_path"].unlink()
    assert not env["state_path"].exists()
    rc3 = bw.main(["--state", str(env["state_path"]), "--out", str(env["root"] / "bot" / "outbox"), "--packets", "--no-issue"])
    assert rc3 == 0

    # Zero duplicate confirmation comments across both post-deletion runs.
    assert len(env["posted_private"]) == 1


def test_verify_only_and_receipts_file_round_trip(monkeypatch, tmp_path):
    """--verify-only writes receipts JSON; watch job loads --receipts-file without running verify()."""
    receipts_file = tmp_path / "verify-receipts.json"
    expected_receipts = {
        "read-restore": {"exit": 0, "signal": "RECEIPT_SHA256 3ff6aee4"},
        "wasi-case-table": {"exit": 0, "signal": "RESULT 7/7"},
        "proto": {"exit": 0, "signal": "25 passed"},
    }
    monkeypatch.setattr(bw, "verify", lambda: expected_receipts)
    monkeypatch.setattr(
        bw, "conditional_events", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("events API must not run in --verify-only"))
    )

    rc_verify = bw.main(["--verify-only", "--receipts-file", str(receipts_file)])
    assert rc_verify == 0
    assert receipts_file.exists()
    assert json.loads(receipts_file.read_text(encoding="utf-8")) == expected_receipts

    # Watch run: forbid verify(), trigger a change via baseline, and load precomputed --receipts-file.
    env = _setup_offline_main(monkeypatch, tmp_path)
    monkeypatch.setattr(
        bw, "verify", lambda: (_ for _ in ()).throw(AssertionError("verify() must not run when --receipts-file is used"))
    )
    monkeypatch.setattr(
        bw,
        "snapshot",
        lambda nums: {
            str(n): {
                "number": n, "title": "t", "state": "open", "labels": [],
                "updated_at": "2026-12-06T00:00:00Z", "comments": 0,
                "last_comment_id": None, "last_comment_user": None,
                "last_comment_at": None, "last_comment_preview": "",
            }
            for n in nums
        },
    )

    rc_watch = bw.main([
        "--state", str(env["state_path"]),
        "--out", str(env["root"] / "bot" / "outbox"),
        "--baseline",
        "--receipts-file", str(receipts_file),
        "--packets",
        "--no-issue",
    ])
    assert rc_watch == 0
    digest = json.loads((env["root"] / "bot" / "outbox" / "latest.json").read_text(encoding="utf-8"))
    assert digest["receipts"] == expected_receipts


def test_backlog_watch_workflow_hardening():
    wf_path = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "backlog-watch.yml"
    text = wf_path.read_text(encoding="utf-8")

    # 1. No curl | bash installer from master anywhere in workflows.
    assert "| bash" not in text
    assert not re.search(r"curl.*\|.*bash", text)
    assert "raw.githubusercontent.com/WasmEdge/WasmEdge/master" not in text

    # 2. Zero mentions of --approve in backlog-watch.yml (cron never runs Leg B).
    assert "--approve" not in text

    # 3. Top-level permissions: {} and two split jobs (verify + watch).
    assert re.search(r"^permissions:\s*\{\s*\}\s*$", text, re.M)
    verify_idx = text.index("\n  verify:")
    watch_idx = text.index("\n  watch:")
    verify_block = text[verify_idx:watch_idx]
    watch_block = text[watch_idx:]

    # 4. Read-only verify job: contents: read, pinned WasmEdge + sha256sum -c, inline pytest, --verify-only, upload-artifact.
    assert re.search(r"contents:\s*read", verify_block)
    assert not re.search(r"^\s+\w+:\s*write\s*$", verify_block, re.M)
    assert "https://github.com/WasmEdge/WasmEdge/releases/download/" in verify_block
    assert re.search(r'WASMEDGE_SHA256:\s*"[0-9a-f]{64}"', verify_block)
    assert "sha256sum -c" in verify_block
    assert "python3 -I checks/full_suite.py" in verify_block
    assert "HERMES_AGENT_ROOT:" in verify_block and "KVNLOO_PLUGIN_CORE:" in verify_block
    runner = (wf_path.parents[2] / "checks/full_suite.py").read_text(encoding="utf-8")
    assert all(name in runner for name in ("proto.test_proto", "conversions.54572-fuzzy-guard.test_hermes_host", "bot.test_bot_gate"))
    assert "--verify-only --receipts-file /tmp/verify-receipts.json" in verify_block
    assert "actions/upload-artifact@v4" in verify_block

    # 5. Write-privileged watch job: needs verify, contents/issues write, NO WasmEdge, download-artifact, --packets, ops-state ledger commit (main stays clean), strict rebase-retry, no checkout -B.
    assert re.search(r"needs:\s*verify", watch_block)
    assert re.search(r"contents:\s*write", watch_block)
    assert re.search(r"issues:\s*write", watch_block)
    assert "wasmedge" not in watch_block.lower()
    assert "actions/download-artifact@v4" in watch_block
    assert "--receipts-file /tmp/verify-receipts.json --record --packets" in watch_block
    assert "checkout -B" not in watch_block
    assert "_ops_state" in watch_block
    assert "pull --rebase" in watch_block and "--autostash" in watch_block
    assert re.search(r"for attempt in 1 2 3\b", watch_block)
    assert "HEAD:ops-state" in watch_block

    # 6. Full YAML parse verification when PyYAML is available.
    try:
        import yaml  # type: ignore[import-not-found]
    except ImportError:
        yaml = None
    if yaml is not None:
        doc = yaml.safe_load(text)
        assert doc["permissions"] == {}
        assert list(doc["jobs"].keys()) == ["verify", "watch"]
        assert doc["jobs"]["verify"]["permissions"] == {"contents": "read"}
        assert doc["jobs"]["watch"]["needs"] == "verify"
        assert doc["jobs"]["watch"]["permissions"] == {"contents": "write", "issues": "write"}


def test_packet_failed_confirmation_is_retried(monkeypatch, tmp_path):
    """A confirmation that never posted MUST be retried (write-after-confirm, F4)."""
    comments = {9: _cmts((910, "c0wb0yp0tat0", "/packet 54572 approve"))}
    batch_state = {"batches": {"9": {"packets": [54572]}}, "processed": {}}
    env = _setup_offline_main(monkeypatch, tmp_path,
                              batch_comments=comments, batch_state=batch_state)
    args = ["backlog_watch.py", "--state", str(env["state_path"]), "--out",
            str(env["root"] / "bot" / "outbox"), "--packets", "--no-issue"]

    def fail_post(num, body):
        raise RuntimeError("simulated 403")

    monkeypatch.setattr(bw, "comment_issue", fail_post)
    with pytest.raises(RuntimeError, match="simulated 403"):
        _run_main(args)
    # Write-after-confirm: the durable id must NOT exist before the post lands.
    bst = json.loads(env["batch_state_path"].read_text())
    assert "packet_comment_id" not in bst.get("processed", {}).get("54572", {})
    # The pending receipt forces a retry, not a suppression.
    posts = []
    monkeypatch.setattr(bw, "comment_issue", lambda n, b: posts.append((n, b)))
    assert _run_main(args) == 0
    assert posts, "failed confirmation was suppressed on retry"
    bst = json.loads(env["batch_state_path"].read_text())
    assert bst["processed"]["54572"]["packet_comment_id"] == 910
    assert bst["processed"]["54572"]["packet_comment_ids"] == [910]


def _load_render_site():
    import importlib.util

    spec = importlib.util.spec_from_file_location("render_site", Path(__file__).resolve().parent.parent / "render_site.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_render_site_renders_ledger_whose_root_is_named_ops_state(tmp_path, monkeypatch):
    # CI renders `--ledger _ops_state`; judging absolute path parts skipped every document (live Pages 404).
    rs = _load_render_site()
    ledger = tmp_path / "_ops_state"
    (ledger / "bot" / "receipts").mkdir(parents=True)
    (ledger / "note.md").write_text("# Note\n\nkept [rel](other.md)", encoding="utf-8")
    (ledger / "other.md").write_text("# Other\n", encoding="utf-8")  # the link target must exist, or it is (correctly) neutralized
    (ledger / "bot" / "receipts" / "r.json").write_text("{}", encoding="utf-8")
    (ledger / "bot" / "state.json").write_text("{}", encoding="utf-8")
    (ledger / "_ops_state").mkdir()
    (ledger / "_ops_state" / "nested.txt").write_text("self-nesting stays skipped", encoding="utf-8")
    (ledger / "index.html").write_text("<h1>hub</h1>", encoding="utf-8")
    out = tmp_path / "_site"
    monkeypatch.setattr(sys, "argv", ["render_site.py", "--ledger", str(ledger), "--out", str(out)])
    assert rs.main() == 0
    assert 'href="other.html"' in (out / "note.html").read_text(encoding="utf-8")
    assert (out / "bot" / "receipts" / "r.json.html").is_file()
    assert (out / "bot" / "receipts" / "index.html").is_file()
    assert not (out / "bot" / "state.json.html").exists()
    assert not (out / "_ops_state").exists()


def test_render_site_fails_when_nothing_renders(tmp_path, monkeypatch, capsys):
    # A 0-document render used to exit 0, so an empty artifact deployed and the live URL served 404.
    rs = _load_render_site()
    ledger = tmp_path / "ledger"
    (ledger / "_ops_state").mkdir(parents=True)  # only skipped content: nothing to publish
    (ledger / "_ops_state" / "x.md").write_text("# skipped\n", encoding="utf-8")
    out = tmp_path / "_site"
    monkeypatch.setattr(sys, "argv", ["render_site.py", "--ledger", str(ledger), "--out", str(out)])
    assert rs.main() == 3
    assert "rendered 0 documents" in capsys.readouterr().out


def test_render_site_fails_without_root_hub_or_sources(tmp_path, monkeypatch):
    # The URL root is the hub: documents without it still 404 at "/", and bare directory indexes are not content.
    rs = _load_render_site()
    out = tmp_path / "_site"
    no_hub = tmp_path / "nohub"
    no_hub.mkdir()
    (no_hub / "note.md").write_text("# Note\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["render_site.py", "--ledger", str(no_hub), "--out", str(out)])
    assert rs.main() == 3
    # A stale hub left in the output dir must not satisfy the gate.
    (out).mkdir(exist_ok=True)
    (out / "index.html").write_text("<h1>stale</h1>", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["render_site.py", "--ledger", str(no_hub), "--out", str(out)])
    assert rs.main() == 3
    # A generated root index in the output must not stand in for the hand-written hub.
    only_dirs = tmp_path / "onlydirs"
    (only_dirs / "empty").mkdir(parents=True)

    def fake_indexes(ledger, out_dir):
        (out_dir / "index.html").write_text("<h1>generated</h1>", encoding="utf-8")
        return 1

    monkeypatch.setattr(rs, "render_dir_indexes", fake_indexes)
    monkeypatch.setattr(sys, "argv", ["render_site.py", "--ledger", str(only_dirs), "--out", str(out)])
    assert rs.main() == 3


def test_render_site_accepts_ledger_with_only_a_hand_written_hub(tmp_path, monkeypatch):
    rs = _load_render_site()
    ledger = tmp_path / "hubonly"
    ledger.mkdir()
    (ledger / "index.html").write_text("<h1>hub</h1>", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["render_site.py", "--ledger", str(ledger), "--out", str(tmp_path / "_site")])
    assert rs.main() == 0
    assert (tmp_path / "_site" / "index.html").read_text(encoding="utf-8") == "<h1>hub</h1>"


def test_authored_index_pages_are_never_overwritten_or_substituted(tmp_path, monkeypatch):
    # index.md renders to index.html: it must neither replace the hand-written hub, stand in for a missing hub,
    # nor be overwritten by the generated directory listing.
    rs = _load_render_site()
    both = tmp_path / "both"
    (both / "reports").mkdir(parents=True)
    (both / "index.html").write_text("<h1>HAND HUB</h1>", encoding="utf-8")
    (both / "index.md").write_text("# md index\n", encoding="utf-8")
    (both / "reports" / "index.md").write_text("# authored landing\n", encoding="utf-8")
    (both / "reports" / "a.md").write_text("# a\n", encoding="utf-8")
    out = tmp_path / "_site"
    monkeypatch.setattr(sys, "argv", ["render_site.py", "--ledger", str(both), "--out", str(out)])
    assert rs.main() == 0
    assert (out / "index.html").read_text(encoding="utf-8") == "<h1>HAND HUB</h1>"
    assert "authored landing" in (out / "reports" / "index.html").read_text(encoding="utf-8")
    md_only = tmp_path / "mdonly"
    md_only.mkdir()
    (md_only / "index.md").write_text("# not a hub\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["render_site.py", "--ledger", str(md_only), "--out", str(out)])
    assert rs.main() == 3


def test_site_workflow_stops_before_tip_when_render_fails(tmp_path):
    # The tip is written only after the renderer succeeds, and nothing may override the default errexit shell.
    import yaml

    wf = yaml.safe_load((Path(__file__).resolve().parent.parent / ".github/workflows/site.yml").read_text(encoding="utf-8"))
    assert "shell" not in (wf.get("defaults") or {}).get("run", {})
    for job in wf["jobs"].values():
        assert "shell" not in (job.get("defaults") or {}).get("run", {})
    for job in (wf["jobs"]["build"],):
        steps = job["steps"]
        idx = [i for i, st in enumerate(steps) if "render_site.py --ledger _ops_state" in st.get("run", "")]
        assert len(idx) == 1
        step = steps[idx[0]]
        assert "shell" not in step  # the default `bash -e` shell is what makes a failing renderer fail the step
        run = step["run"]
        assert run.index("render_site.py") < run.index("_site/tip.txt")
        assert "set +e" not in run and "|| true" not in run
        assert "continue-on-error" not in step
        # Behavioural: run the step's script under the default shell with a failing renderer; no tip may appear.
        work = tmp_path / "wd"
        stubs = tmp_path / "bin"
        (work / "_site").mkdir(parents=True)
        stubs.mkdir()
        for name, body in (("python3", 'case "$*" in *render_site.py*) echo ran > renderer-ran; exit 3;; esac; exit 0'), ("pip", "exit 0")):
            _executable(stubs / name, "#!/bin/sh\n" + body + "\n")
        script = re.sub(r"\$\{\{[^}]*\}\}", "key", run)
        done = _workflow(script, cwd=work, stubs=stubs)
        assert (work / "renderer-ran").is_file()  # the failure came from the renderer, not an earlier command
        assert done.returncode == 3
        assert not (work / "_site" / "tip.txt").exists()


def test_render_site_neutralizes_upstream_controlled_fields(tmp_path):
    # Titles, labels and states come from upstream; the digest only escapes some of them, and markdown link
    # syntax survives escaping. Once the 404 is fixed these pages are public, so the renderer must allowlist.
    rs = _load_render_site()
    digest = {"generated_at": "2026-12-10T00:00:00Z", "item_count": 1, "changes": [
        {"number": 1, "type": "new", "title": "<img src=x onerror=alert(1)> [x](javascript:alert(3))"},
        {"number": 2, "type": "labels", "from": ["a"], "to": ["<img src=x onerror=alert(4)>"]},
        {"number": 3, "type": "state", "from": "open", "to": "<script>alert(5)</script>"},
    ]}
    src = tmp_path / "ledger"
    src.mkdir()
    (src / "digest.md").write_text(bw.render_markdown(digest), encoding="utf-8")
    out = tmp_path / "site"
    rs.render_markdown(src / "digest.md", Path("digest.md"), out)
    page = (out / "digest.html").read_text(encoding="utf-8").lower()
    for needle in ("<script", "javascript:", "<img src=x"):
        assert needle not in page, needle
    assert not re.search(r"<[^>]*onerror", page)  # escaped inert text is fine; a live attribute is not
    assert 'href="https://github.com/' in page  # links survive the sanitizer
    assert "<img" not in rs.safe_fragment("<p><img src='https://tracker.example/q.png'></p>")


def test_digest_dedupe_sha_ignores_timestamp_but_not_content():
    # The old key hashed generated_at, so an unchanged backlog re-posted every 30 minutes (Issue #1 overlap ~1.0).
    base = {"generated_at": "2026-12-10T00:00:00Z", "item_count": 3, "changes": [{"number": 1, "type": "state"}], "receipts": {}}
    later = {**base, "generated_at": "2026-12-10T00:30:00Z", "sha256": "volatile"}
    assert bw.digest_dedupe_sha(base) == bw.digest_dedupe_sha(later)
    assert bw.digest_dedupe_sha(base) != bw.digest_dedupe_sha({**base, "changes": []})
    # Receipts carry pytest elapsed time ("5 passed in 0.31s"), which differs on every run.
    noisy = {**base, "receipts": {"proto": {"exit": 0, "signal": "5 passed in 0.31s"}}}
    noisier = {**base, "receipts": {"proto": {"exit": 0, "signal": "5 passed in 0.47s"}}}
    assert bw.digest_dedupe_sha(noisy) == bw.digest_dedupe_sha(noisier)


_BOT = {"login": "github-actions[bot]", "type": "Bot"}


def _fake_issue_api(monkeypatch, bodies, issue_body=""):
    """Serve `bodies` as an issue's comments through the real paginating reader."""
    calls = []

    def fake_run(cmd, timeout=90):
        calls.append(cmd[-1])
        url = cmd[-1]
        if "/comments" in url:
            page = int(url.rsplit("page=", 1)[1])
            batch = [dict({"id": i + 1}, **(b if isinstance(b, dict) else {"body": b, "user": _BOT}))
                     for i, b in enumerate(bodies[(page - 1) * 100:page * 100], start=(page - 1) * 100)]
            return subprocess.CompletedProcess(cmd, 0, json.dumps(batch), "")
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"comments": len(bodies), "body": issue_body, "user": _BOT}), "")

    monkeypatch.setattr(bw, "_run", fake_run)
    return calls


def test_lost_state_commit_cannot_cause_a_reannounce(monkeypatch):
    # Posting precedes the durable state commit; if the job fails in between, state is lost but the comment is not.
    key = bw.digest_dedupe_sha({"changes": [{"number": 1, "type": "state", "from": "open", "to": "closed"}]})
    _fake_issue_api(monkeypatch, ["older", f"x\n{bw.digest_marker(key)}\n", "human reply"] + ["human noise"] * 150)
    assert bw.already_posted(7, key)  # found past 150 later human comments, on a later page
    assert not bw.already_posted(7, bw.digest_dedupe_sha({"changes": []}))


def test_newest_marker_is_found_beyond_a_thousand_later_comments(monkeypatch):
    # A truncated scan would fall back to the older issue-body marker and suppress a legitimate repeat of that digest.
    older, newest = bw.digest_dedupe_sha({"changes": [], "baseline": True}), bw.digest_dedupe_sha({"changes": [{"number": 1}]})
    bodies = [bw.digest_marker(newest)] + ["human"] * 1100
    _fake_issue_api(monkeypatch, bodies, issue_body=bw.digest_marker(older))
    assert bw.last_posted_key(7) == newest
    assert not bw.already_posted(7, older)


def test_newest_marker_rejects_repeated_tail_pages(monkeypatch):
    calls = []

    def fake_run(cmd, timeout=90):
        if "/comments?" not in cmd[-1]:
            return subprocess.CompletedProcess(cmd, 0, '{"comments": 0}', "")
        calls.append(cmd)
        if len(calls) > 2:
            raise AssertionError("tail paging did not reject repeated comments")
        return subprocess.CompletedProcess(cmd, 0, '[{"id": 42, "user": {"login": "someone"}}]', "")

    monkeypatch.setattr(bw, "_run", fake_run)
    with pytest.raises(RuntimeError, match="duplicate"):
        bw.last_posted_key(7)


@pytest.mark.parametrize("case", ["missing", "duplicate-page", "duplicate-across-pages"])
def test_newest_marker_rejects_bad_backward_pages(monkeypatch, case):
    marker = bw.digest_marker("a" * 64)
    if case == "missing":
        pages = {1: [{"body": marker, "user": _BOT}]}
    elif case == "duplicate-page":
        pages = {1: [{"id": 1, "body": "other", "user": _BOT}, {"id": 1, "body": marker, "user": _BOT}]}
    else:
        pages = {1: [{"id": 2, "body": marker, "user": _BOT}],
                 2: [{"id": n, "body": "noise", "user": _BOT} for n in range(2, 102)]}

    def fake_run(cmd, timeout=90):
        if "/comments?" not in cmd[-1]:
            return subprocess.CompletedProcess(cmd, 0, json.dumps({"comments": 101 if case == "duplicate-across-pages" else 2}), "")
        page = int(cmd[-1].rsplit("page=", 1)[1])
        return subprocess.CompletedProcess(cmd, 0, json.dumps(pages.get(page, [])), "")

    monkeypatch.setattr(bw, "_run", fake_run)
    with pytest.raises(RuntimeError, match="invalid comment ID|duplicate"):
        bw.last_posted_key(7)


def test_repeating_transition_sequence_still_announces_the_final_flip(monkeypatch):
    # open->closed, closed->open, open->closed: the third digest equals the first, but the last watcher post differs.
    flip = lambda a, b: bw.digest_dedupe_sha({"changes": [{"number": 1, "type": "state", "from": a, "to": b}]})
    first, second = flip("open", "closed"), flip("closed", "open")
    assert first != second
    _fake_issue_api(monkeypatch, [bw.digest_marker(first), bw.digest_marker(second)])
    assert not bw.already_posted(7, first)
    assert bw.already_posted(7, second)


def test_issue_body_is_the_newest_post_when_there_are_no_comments(monkeypatch):
    key = bw.digest_dedupe_sha({"changes": [{"number": 1, "type": "state"}]})
    _fake_issue_api(monkeypatch, [], issue_body=f"first post\n{bw.digest_marker(key)}")
    assert bw.already_posted(7, key)
    assert not bw.already_posted(7, bw.digest_dedupe_sha({"changes": []}))


def test_baselines_with_different_content_do_not_share_a_key():
    base = {"baseline": True, "changes": [], "item_count": 3, "receipts": {"proto": {"exit": 0, "signal": "5 passed in 0.3s"}}}
    assert bw.digest_dedupe_sha(base) != bw.digest_dedupe_sha({**base, "item_count": 4})
    assert bw.digest_dedupe_sha(base) != bw.digest_dedupe_sha({**base, "receipts": {"proto": {"exit": 1, "signal": "1 failed"}}})
    assert bw.digest_dedupe_sha(base) == bw.digest_dedupe_sha({**base, "receipts": {"proto": {"exit": 0, "signal": "5 passed in 9.9s"}}})


def test_reused_watch_issue_still_posts_a_changed_digest(monkeypatch, tmp_path):
    # A reused issue must not be assumed up to date: its newest marker may belong to an older digest.
    env = _setup_offline_main(monkeypatch, tmp_path, state_data={"issue_number": None})
    fresh = {**json.loads(env["state_path"].read_text())["items"]["54572"], "state": "closed", "updated_at": "2026-12-07T00:00:00Z"}
    monkeypatch.setattr(bw, "snapshot_issue", lambda number: dict(fresh))
    event = {"id": "e1", "type": "IssuesEvent", "actor": {"login": "u"}, "payload": {"action": "closed", "issue": {"number": 54572, "title": "t"}}}
    monkeypatch.setattr(bw, "conditional_events", lambda etag, *_: (200, etag, [event]))
    monkeypatch.setattr(bw, "find_watch_issue", lambda: 42)
    monkeypatch.setattr(bw, "last_posted_key", lambda n: "f" * 64)  # an older digest
    created, posted = [], []
    monkeypatch.setattr(bw, "create_issue", lambda body: created.append(body) or 99)
    monkeypatch.setattr(bw, "comment_issue", lambda num, body: posted.append((num, body)))
    _run_main(["backlog_watch.py", "--state", str(env["state_path"]), "--out", str(env["root"] / "bot" / "outbox")])
    assert created == [] and [n for n, _ in posted] == [42]


def test_existing_watch_issue_is_reused_instead_of_duplicated(monkeypatch):
    issues = [
        {"number": 4, "title": "Backlog watch — human review", "body": "no marker"},
        {"number": 5, "title": "Backlog watch — human review", "body": "x " + bw.digest_marker("a" * 64), "pull_request": {}},
        {"number": 6, "title": "Backlog watch — human review", "body": "x " + bw.digest_marker("a" * 64), "user": _BOT},
    ]
    human = {"number": 3, "title": "Backlog watch — human review", "body": "x " + bw.digest_marker("a" * 64), "user": {"login": "someone", "type": "User"}}
    monkeypatch.setattr(bw, "_run", lambda cmd, timeout=90: subprocess.CompletedProcess(cmd, 0, json.dumps([human] + issues), ""))
    assert bw.find_watch_issue() == 6  # a human-authored lookalike is not the watch issue
    monkeypatch.setattr(bw, "_run", lambda cmd, timeout=90: subprocess.CompletedProcess(cmd, 0, "[]", ""))
    assert bw.find_watch_issue() is None
    # Found on a later page: 100 unrelated issues first.
    pages = {1: [{"number": n, "title": "other", "body": ""} for n in range(100)], 2: [issues[2]]}
    monkeypatch.setattr(bw, "_run", lambda cmd, timeout=90: subprocess.CompletedProcess(cmd, 0, json.dumps(pages[int(cmd[-1].rsplit("page=", 1)[1])]), ""))
    assert bw.find_watch_issue() == 6
    # Beyond ten full pages: the newest issue is last in an ascending list.
    full = lambda p: [{"number": p * 1000 + n, "title": "other", "body": ""} for n in range(100)]
    pages = {**{p: full(p) for p in range(1, 13)}, 13: [issues[2]]}
    monkeypatch.setattr(bw, "_run", lambda cmd, timeout=90: subprocess.CompletedProcess(cmd, 0, json.dumps(pages[int(cmd[-1].rsplit("page=", 1)[1])]), ""))
    assert bw.find_watch_issue() == 6


def test_watch_job_restores_state_from_ledger_before_running(tmp_path, monkeypatch):
    # The cache saves only on job success, and the job used to fail at commit, so state never advanced.
    # Execute the real workflow step rather than grepping for it.
    import yaml  # CI installs pyyaml; no silent skip
    wf = yaml.safe_load((Path(__file__).resolve().parent.parent / ".github" / "workflows" / "backlog-watch.yml").read_text(encoding="utf-8"))
    steps = wf["jobs"]["watch"]["steps"]
    names = [s.get("name", "") for s in steps]
    idx = next(i for i, n in enumerate(names) if n.startswith("Restore state and batch-state"))
    assert idx > next(i for i, n in enumerate(names) if n == "Restore watch state")
    assert idx < next(i for i, n in enumerate(names) if n.startswith("Watch backlog"))
    script = steps[idx]["run"].split("<<'PY'\n", 1)[1].rsplit("PY", 1)[0]
    (tmp_path / "_ops_state" / "bot").mkdir(parents=True)
    (tmp_path / "bot").mkdir()
    (tmp_path / "_ops_state" / "bot" / "state.json").write_text('{"issue_number": 1}', encoding="utf-8")
    (tmp_path / "bot" / "state.json").write_text('{"stale": true}', encoding="utf-8")  # as restored from cache
    monkeypatch.chdir(tmp_path)
    exec(compile(script, "restore-step", "exec"), {})
    assert json.loads((tmp_path / "bot" / "state.json").read_text()) == {"issue_number": 1}
    assert (tmp_path / "bot" / "batch-state.json").read_text().strip() == "{}"


def test_site_workflow_chains_on_successful_watch_without_touching_watch_gate():
    import yaml  # CI installs pyyaml; no silent skip

    wf_dir = Path(__file__).resolve().parent.parent / ".github" / "workflows"
    site = yaml.safe_load((wf_dir / "site.yml").read_text(encoding="utf-8"))
    triggers = site.get("on", site.get(True))  # PyYAML parses a bare `on` key as boolean True
    assert triggers["workflow_run"] == {"workflows": ["backlog-watch"], "types": ["completed"]}
    assert "conclusion == 'success'" in site["jobs"]["build"]["if"]
    assert "head_branch == github.event.repository.default_branch" in site["jobs"]["build"]["if"]
    # Job-level concurrency: a workflow_run skipped by `if` must not enter the group and replace a pending deploy.
    assert "concurrency" not in site
    assert site["jobs"]["build"]["concurrency"] == {"group": "pages", "cancel-in-progress": False}
    # Only the default branch or ops-state may deploy; a feature-branch dispatch must not replace the live site.
    assert "github.ref_name == 'ops-state'" in site["jobs"]["build"]["if"]
    assert site["permissions"] == {"contents": "read", "pages": "write", "id-token": "write"}
    watch = yaml.safe_load((wf_dir / "backlog-watch.yml").read_text(encoding="utf-8"))
    assert watch["name"] == "backlog-watch"


def test_verify_job_installs_every_module_its_test_run_imports():
    import yaml  # CI installs pyyaml; no silent skip

    wf = yaml.safe_load((Path(__file__).resolve().parent.parent / ".github" / "workflows" / "backlog-watch.yml").read_text(encoding="utf-8"))
    install = next(s["run"] for s in wf["jobs"]["verify"]["steps"] if s.get("name", "").startswith("Install verification Python deps"))
    assert "-r requirements.txt" in install
    dependencies = (Path(__file__).resolve().parents[1] / "requirements.txt").read_text(encoding="utf-8")
    packages = {re.split(r"[<>=!~;\s]", line.strip())[0].lower() for line in dependencies.splitlines()
                if line.strip() and not line.lstrip().startswith("#")}
    assert {"pytest", "markdown", "bleach", "pyyaml"} <= packages
    if (Path(__file__).resolve().parents[1] / "kernel/ark.py").exists():
        assert "academic-research-kernel" in packages


def test_main_posts_once_even_when_the_state_commit_is_lost(monkeypatch, tmp_path):
    # End to end through main(): run, "lose" the state file, run again with the same upstream facts.
    env = _setup_offline_main(monkeypatch, tmp_path)
    fresh = {**json.loads(env["state_path"].read_text())["items"]["54572"], "state": "closed", "updated_at": "2026-12-07T00:00:00Z"}
    monkeypatch.setattr(bw, "snapshot_issue", lambda number: dict(fresh))
    event = {"id": "e1", "type": "IssuesEvent", "actor": {"login": "u"}, "payload": {"action": "closed", "issue": {"number": 54572, "title": "t"}}}
    monkeypatch.setattr(bw, "conditional_events", lambda etag, *_: (200, etag, [event]))
    original = env["state_path"].read_text(encoding="utf-8")
    posted = []
    monkeypatch.setattr(bw, "comment_issue", lambda num, body: posted.append(body))
    monkeypatch.setattr(bw, "last_posted_key", lambda n: bw._MARKER_RE.search(posted[-1]).group(1) if posted else None)
    args = ["backlog_watch.py", "--state", str(env["state_path"]), "--out", str(env["root"] / "bot" / "outbox")]
    _run_main(args)
    assert len(posted) == 1 and bw._MARKER_RE.search(posted[0])
    env["state_path"].write_text(original, encoding="utf-8")  # the job failed before committing state
    _run_main(args)
    assert len(posted) == 1


def test_identical_text_events_with_different_comment_ids_get_different_keys():
    # A comment replaced by an identical one: same counts, same preview, different upstream identity.
    digest = {"changes": [{"number": 1, "type": "comments", "from": 2, "to": 2, "user": "u", "preview": "same"}]}
    one = {"1": {"updated_at": "2026-12-07T00:00:00Z", "last_comment_id": 11}}
    two = {"1": {"updated_at": "2026-12-07T00:05:00Z", "last_comment_id": 12}}
    assert bw.digest_dedupe_sha(digest, one) != bw.digest_dedupe_sha(digest, two)
    assert bw.digest_dedupe_sha(digest, one) == bw.digest_dedupe_sha(digest, dict(one))  # a replay is still a duplicate


def test_stale_state_cannot_veto_a_post_when_a_newer_marker_exists(monkeypatch, tmp_path):
    # Post B succeeded but its state commit failed, so state still says A. When A recurs, B is the newest post: announce A.
    env = _setup_offline_main(monkeypatch, tmp_path)
    fresh = {**json.loads(env["state_path"].read_text())["items"]["54572"], "state": "closed", "updated_at": "2026-12-07T00:00:00Z"}
    monkeypatch.setattr(bw, "snapshot_issue", lambda number: dict(fresh))
    event = {"id": "e1", "type": "IssuesEvent", "actor": {"login": "u"}, "payload": {"action": "closed", "issue": {"number": 54572, "title": "t"}}}
    monkeypatch.setattr(bw, "conditional_events", lambda etag, *_: (200, etag, [event]))
    posted = []
    monkeypatch.setattr(bw, "comment_issue", lambda num, body: posted.append(body))
    monkeypatch.setattr(bw, "last_posted_key", lambda n: None)
    args = ["backlog_watch.py", "--state", str(env["state_path"]), "--out", str(env["root"] / "bot" / "outbox")]
    original = json.loads(env["state_path"].read_text())
    _run_main(args)
    key_a = bw._MARKER_RE.search(posted[0]).group(1)
    stale = {**original, "last_posted_digest_sha": key_a}  # committed state still remembers A
    env["state_path"].write_text(json.dumps(stale), encoding="utf-8")
    monkeypatch.setattr(bw, "last_posted_key", lambda n: "b" * 64)  # but the newest comment on the issue is B
    _run_main(args)
    assert len(posted) == 2


def test_directory_index_lists_markdown_only_reports(tmp_path):
    rs = _load_render_site()
    ledger = tmp_path / "ledger"
    (ledger / "bot" / "reports").mkdir(parents=True)
    (ledger / "bot" / "reports" / "2026-12-10.md").write_text("# report", encoding="utf-8")
    (ledger / "bot" / "reports" / "data.json").write_text("{}", encoding="utf-8")
    (ledger / "index.html").write_text("<h1>hub</h1>", encoding="utf-8")
    out = tmp_path / "site"
    sys.argv, old = ["render_site.py", "--ledger", str(ledger), "--out", str(out)], sys.argv
    try:
        assert rs.main() == 0
    finally:
        sys.argv = old
    listing = (out / "bot" / "reports" / "index.html").read_text(encoding="utf-8")
    assert 'href="2026-12-10.html"' in listing and 'href="data.json.html"' in listing
    assert 'href="reports/index.html"' in (out / "bot" / "index.html").read_text(encoding="utf-8")


def test_look_alike_events_with_distinct_ids_both_announce(monkeypatch, tmp_path):
    # Two reviews with identical user/action/preview on an unchanged snapshot differ only by event id.
    env = _setup_offline_main(monkeypatch, tmp_path)
    original = env["state_path"].read_text(encoding="utf-8")
    unchanged = json.loads(original)["items"]["54572"]
    monkeypatch.setattr(bw, "snapshot_issue", lambda number: dict(unchanged))
    posted = []
    monkeypatch.setattr(bw, "comment_issue", lambda num, body: posted.append(body))
    monkeypatch.setattr(bw, "last_posted_key", lambda n: bw._MARKER_RE.search(posted[-1]).group(1) if posted else None)

    def review(event_id):
        return {"id": event_id, "type": "IssuesEvent", "actor": {"login": "u"}, "payload": {"action": "labeled", "issue": {"number": 54572, "title": "t"}}}

    args = ["backlog_watch.py", "--state", str(env["state_path"]), "--out", str(env["root"] / "bot" / "outbox")]
    for event_id in ("e1", "e2"):
        monkeypatch.setattr(bw, "conditional_events", lambda etag, *_, ev=review(event_id): (200, etag, [ev]))
        _run_main(args)
    assert len(posted) == 2
    env["state_path"].write_text(original, encoding="utf-8")  # replay of e2 after a lost commit stays a duplicate
    _run_main(args)
    assert len(posted) == 2


def test_every_unseen_event_for_one_issue_is_announced_after_a_lost_commit(monkeypatch, tmp_path):
    # e1 posted but its state commit failed; e2 then arrives and the API lists [e2, e1]. e2 must be announced, e1 not again.
    env = _setup_offline_main(monkeypatch, tmp_path)
    original = env["state_path"].read_text(encoding="utf-8")
    unchanged = json.loads(original)["items"]["54572"]
    monkeypatch.setattr(bw, "snapshot_issue", lambda number: dict(unchanged))
    posted = []
    monkeypatch.setattr(bw, "comment_issue", lambda num, body: posted.append(body))
    monkeypatch.setattr(bw, "last_posted_key", lambda n: bw._MARKER_RE.search(posted[-1]).group(1) if posted else None)
    monkeypatch.setattr(bw, "posted_event_ids", lambda n: set((bw._EVENTS_RE.search(posted[-1]).group(1) if posted and bw._EVENTS_RE.search(posted[-1]) else "").split(",")) - {""})

    def ev(event_id):
        return {"id": event_id, "type": "IssuesEvent", "actor": {"login": "u"}, "payload": {"action": "labeled", "issue": {"number": 54572, "title": "t"}}}

    args = ["backlog_watch.py", "--state", str(env["state_path"]), "--out", str(env["root"] / "bot" / "outbox")]
    monkeypatch.setattr(bw, "conditional_events", lambda etag, *_: (200, etag, [ev("e1")]))
    _run_main(args)
    env["state_path"].write_text(original, encoding="utf-8")  # commit lost
    monkeypatch.setattr(bw, "conditional_events", lambda etag, *_: (200, etag, [ev("e2"), ev("e1")]))
    _run_main(args)
    assert len(posted) == 2
    latest = json.loads((env["root"] / "bot" / "outbox" / "latest.json").read_text(encoding="utf-8"))
    assert [c["event_id"] for c in latest["changes"]] == ["e2"]  # e1 is already in the first post: no overlap
    assert bw._EVENTS_RE.search(posted[-1]).group(1) == "e1,e2"
    env["state_path"].write_text(original, encoding="utf-8")  # replay in the opposite API order is still a duplicate
    monkeypatch.setattr(bw, "conditional_events", lambda etag, *_: (200, etag, [ev("e1"), ev("e2")]))
    _run_main(args)
    assert len(posted) == 2


def test_human_quoting_a_marker_cannot_suppress_a_watcher_post(monkeypatch):
    older, newest = bw.digest_dedupe_sha({"changes": [{"number": 1}]}), bw.digest_dedupe_sha({"changes": [{"number": 2}]})
    human = {"body": f"quote: {bw.digest_marker(older)}", "user": {"login": "someone", "type": "User"}}
    _fake_issue_api(monkeypatch, [bw.digest_marker(newest), human])
    assert bw.last_posted_key(7) == newest
    assert not bw.already_posted(7, older)


def test_foreign_bot_quoting_a_marker_cannot_suppress_a_watcher_post(monkeypatch):
    older, newest = bw.digest_dedupe_sha({"changes": [{"number": 1}]}), bw.digest_dedupe_sha({"changes": [{"number": 2}]})
    foreign = {"body": f"mirror: {bw.digest_marker(older)}", "user": {"login": "other-app[bot]", "type": "Bot"}}
    _fake_issue_api(monkeypatch, [bw.digest_marker(newest), foreign])
    assert bw.last_posted_key(7) == newest
    assert not bw.already_posted(7, older)


def test_event_is_kept_next_to_a_snapshot_change_and_issue_order_is_deterministic(monkeypatch, tmp_path):
    env = _setup_offline_main(monkeypatch, tmp_path)
    base = json.loads(env["state_path"].read_text(encoding="utf-8"))["items"]["54572"]
    monkeypatch.setattr(bw, "snapshot_issue", lambda number: {**base, "state": "closed" if base.get("state") != "closed" else "open"})
    monkeypatch.setattr(bw, "comment_issue", lambda num, body: None)
    monkeypatch.setattr(bw, "last_posted_key", lambda n: None)
    ev = {"id": "e9", "type": "IssuesEvent", "actor": {"login": "u"}, "payload": {"action": "labeled", "issue": {"number": 54572, "title": "t"}}}
    monkeypatch.setattr(bw, "conditional_events", lambda etag, *_: (200, etag, [ev]))
    _run_main(["backlog_watch.py", "--state", str(env["state_path"]), "--out", str(env["root"] / "bot" / "outbox")])
    latest = json.loads((env["root"] / "bot" / "outbox" / "latest.json").read_text(encoding="utf-8"))
    kinds = {c["type"] for c in latest["changes"]}
    assert "activity" in kinds and len(kinds) > 1


def test_render_site_prefers_fresh_render_over_stale_static_twin(tmp_path, monkeypatch):
    rs = _load_render_site()
    led, out = tmp_path / "led", tmp_path / "out"
    led.mkdir()
    (led / "latest.json").write_text('{"fresh": 1}', encoding="utf-8")
    (led / "latest.json.html").write_text("<p>STALE</p>", encoding="utf-8")
    (led / "index.html").write_text("<h1>hub</h1>", encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["render_site.py", "--ledger", str(led), "--out", str(out)])
    assert rs.main() == 0
    assert "STALE" not in (out / "latest.json.html").read_text(encoding="utf-8")


def test_lost_commit_does_not_repeat_a_transition_when_a_new_event_arrives(monkeypatch, tmp_path):
    env = _setup_offline_main(monkeypatch, tmp_path)
    original = env["state_path"].read_text(encoding="utf-8")
    base = json.loads(original)["items"]["54572"]
    monkeypatch.setattr(bw, "snapshot_issue", lambda number: {**base, "state": "closed"})
    posted = []
    monkeypatch.setattr(bw, "comment_issue", lambda num, body: posted.append(body))
    newest = lambda: posted[-1] if posted else ""
    monkeypatch.setattr(bw, "_newest_bot_post", lambda n: newest())
    monkeypatch.setattr(bw, "posted_event_ids", lambda n: set(((bw._EVENTS_RE.search(newest()) or [None, ""])[1]).split(",")) - {""})
    monkeypatch.setattr(bw, "posted_change_fingerprints", lambda n: set(((bw._CHANGES_RE.search(newest()) or [None, ""])[1]).split(",")) - {""})
    monkeypatch.setattr(bw, "last_posted_key", lambda n: bw._MARKER_RE.search(newest()).group(1) if posted else None)

    def ev(event_id):
        return {"id": event_id, "type": "IssuesEvent", "actor": {"login": "u"}, "payload": {"action": "closed", "issue": {"number": 54572, "title": "t"}}}

    args = ["backlog_watch.py", "--state", str(env["state_path"]), "--out", str(env["root"] / "bot" / "outbox")]
    monkeypatch.setattr(bw, "conditional_events", lambda etag, *_: (200, etag, [ev("e1")]))
    _run_main(args)
    env["state_path"].write_text(original, encoding="utf-8")  # commit lost
    monkeypatch.setattr(bw, "conditional_events", lambda etag, *_: (200, etag, [ev("e2"), ev("e1")]))
    _run_main(args)
    latest = json.loads((env["root"] / "bot" / "outbox" / "latest.json").read_text(encoding="utf-8"))
    assert [c["type"] for c in latest["changes"]] == ["activity"] and latest["changes"][0]["event_id"] == "e2"
    saved = json.loads(env["state_path"].read_text(encoding="utf-8"))
    assert saved["items"]["54572"]["state"] == "closed"  # the snapshot was refreshed even though e1 was filtered
    env["state_path"].write_text(original, encoding="utf-8")  # a retry that sees only the already-announced event
    monkeypatch.setattr(bw, "conditional_events", lambda etag, *_: (200, etag, [ev("e1")]))
    _run_main(args)
    assert json.loads(env["state_path"].read_text(encoding="utf-8"))["items"]["54572"]["state"] == "closed"


def test_lost_state_with_no_issue_number_reconciles_before_filtering_announced_events(monkeypatch, tmp_path):
    env = _setup_offline_main(monkeypatch, tmp_path, state_data={"issue_number": None})
    first = {"id": "e1", "type": "IssuesEvent", "actor": {"login": "u"}, "payload": {"action": "labeled", "issue": {"number": 54572, "title": "t"}}}
    second = {**first, "id": "e2"}
    unchanged = json.loads(env["state_path"].read_text(encoding="utf-8"))["items"]["54572"]
    monkeypatch.setattr(bw, "snapshot_issue", lambda number: dict(unchanged))
    monkeypatch.setattr(bw, "find_watch_issue", lambda: 42)
    monkeypatch.setattr(bw, "create_issue", lambda body: pytest.fail("must reuse the existing watch issue"))
    posted = []
    monkeypatch.setattr(bw, "comment_issue", lambda num, body: posted.append(body))
    monkeypatch.setattr(bw, "posted_event_ids", lambda n: {"e1"})
    monkeypatch.setattr(bw, "last_posted_key", lambda n: None)
    monkeypatch.setattr(bw, "conditional_events", lambda etag, *_: (200, etag, [first, second]))
    _run_main(["backlog_watch.py", "--state", str(env["state_path"]), "--out", str(env["root"] / "bot" / "outbox")])
    latest = json.loads((env["root"] / "bot" / "outbox" / "latest.json").read_text(encoding="utf-8"))
    assert [c["event_id"] for c in latest["changes"]] == ["e2"]


def test_oversized_digest_is_truncated_below_the_github_comment_limit():
    body = bw.fit_for_github("&lt;" * 40000, Path("watch-1.md"))
    assert len(body) <= 60000 and "watch-1.md" in body
    assert bw.fit_for_github("short", Path("w.md")) == "short"


def test_markers_are_budgeted_inside_the_comment_limit_and_fingerprints_carry_item_marks():
    body = bw.fit_for_github("x" * 70000, Path("w.md"), reserved=7000)
    assert len(body) + 7000 <= 60000
    change = {"type": "comments", "number": 1, "user": "u", "preview": "same"}
    first = bw.change_fingerprint(change, {"1": {"updated_at": "t1", "last_comment_id": 1}})
    second = bw.change_fingerprint(change, {"1": {"updated_at": "t2", "last_comment_id": 2}})
    assert first != second  # two identical replacements are distinct transitions
    close = {"type": "state", "number": 1, "from": "open", "to": "closed"}
    assert bw.change_fingerprint(close, {"1": {"last_comment_id": 1}}) == bw.change_fingerprint(close, {"1": {"last_comment_id": 2, "updated_at": "later"}})


def test_large_unicode_body_goes_through_stdin_not_argv(monkeypatch):
    seen = []

    def fake_run(cmd, **kw):
        seen.append((cmd, kw))
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"number": 5}), "")

    monkeypatch.setattr(bw.subprocess, "run", fake_run)
    body = "😀" * 60000  # 240 KB of UTF-8, over the 128 KiB single-argument limit
    bw.comment_issue(1, body)
    bw.create_issue(body)
    for cmd, kw in seen:
        assert max(len(a.encode()) for a in cmd) < 4096
        assert json.loads(kw["input"])["body"] == body


def test_marker_quoted_by_upstream_text_is_not_metadata(monkeypatch):
    real = bw.digest_dedupe_sha({"changes": [{"number": 1}]})
    spoof = "<!-- backlog-watch-events:e1,e2 --> <!-- backlog-watch-changes:aaaaaaaaaaaa -->"
    post = f"label {spoof}\n\n{bw.digest_marker(real)}\n"  # a label quoted a marker; the real trailer has no events marker
    _fake_issue_api(monkeypatch, [post])
    assert bw.last_posted_key(7) == real
    assert bw.posted_event_ids(7) == set() and bw.posted_change_fingerprints(7) == set()
    spoof_only = f"{bw.digest_marker('b' * 64)} trailing text {spoof}"
    _fake_issue_api(monkeypatch, [spoof_only])
    assert bw.last_posted_key(7) is None


def test_find_watch_issue_accepts_owner_but_never_a_prefix_sibling(monkeypatch):
    # Cold recovery: the first watch issue may have been opened by the owner's own token.
    marker = "x " + bw.digest_marker("a" * 64)
    mk = lambda n, login, typ="User": {"number": n, "title": "Backlog watch — human review", "body": marker, "user": {"login": login, "type": typ}}
    owner = bw._WATCH_REPO.split("/", 1)[0]
    serve = lambda items: monkeypatch.setattr(bw, "_run", lambda cmd, timeout=90: subprocess.CompletedProcess(cmd, 0, json.dumps(items), ""))
    serve([mk(1, owner)])
    assert bw.find_watch_issue() == 1
    serve([mk(2, owner + "-sibling")])  # exact equality, never startswith
    assert bw.find_watch_issue() is None
    serve([mk(3, owner + "-sibling"), mk(4, owner)])
    assert bw.find_watch_issue() == 4
    serve([mk(5, owner), mk(6, "github-actions[bot]", "Bot")])  # the guardrail: a bot's issue wins even when the owner's comes first
    assert bw.find_watch_issue() == 6
    # The real #1 (opened by the owner before the trailer format existed) carries no marker at all.
    bare = lambda n, login, typ="User", title="Backlog watch — human review": {"number": n, "title": title, "body": "# Backlog watch\n\n@owner", "user": {"login": login, "type": typ}}
    serve([bare(1, owner)])
    assert bw.find_watch_issue() == 1
    serve([bare(2, owner + "-sibling"), bare(3, "github-actions[bot]", "Bot")])  # a bot's issue still needs its trailer
    assert bw.find_watch_issue() is None
    serve([bare(4, owner, title="Something else"), bare(5, owner), mk(6, "github-actions[bot]", "Bot")])
    assert bw.find_watch_issue() == 6


def test_newest_bot_post_rejects_non_list_comment_payload(monkeypatch):
    def fake_run(cmd, timeout=90):
        if cmd[-1].endswith("/issues/9"):
            return subprocess.CompletedProcess(cmd, 0, json.dumps({"comments": 1}), "")
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"message": "rate limited"}), "")
    monkeypatch.setattr(bw, "_run", fake_run)
    with pytest.raises(RuntimeError):
        bw._newest_bot_post(9)


def test_newest_bot_post_reads_past_a_stale_comment_count(monkeypatch):
    # The count said 100 (one full page) but a watcher post landed after it was read: page 2 holds the newest marker.
    old, new = "a" * 64, "b" * 64
    pages = {1: [{"user": {"login": "github-actions[bot]", "type": "Bot"}, "body": f"x\n<!-- backlog-watch:{old} -->"}] * 100,
             2: [{"id": 101, "user": {"login": "github-actions[bot]", "type": "Bot"}, "body": f"y\n<!-- backlog-watch:{new} -->"}]}

    def fake_run(cmd, timeout=90):
        url = cmd[-1]
        if url.endswith("/issues/9"):
            return subprocess.CompletedProcess(cmd, 0, json.dumps({"comments": 100}), "")
        return subprocess.CompletedProcess(cmd, 0, json.dumps(pages.get(int(url.rsplit("page=", 1)[1]), [])), "")
    monkeypatch.setattr(bw, "_run", fake_run)
    assert bw.last_posted_key(9) == new


# ---- item 2: _commit_ops_state durability ------------------------------------------------------

def _git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True).stdout.strip()


def _bare(origin, *args):
    return subprocess.run(["git", "--git-dir", str(origin), *args], capture_output=True, text=True, check=True).stdout.strip()


def _ops_fixture(tmp_path: Path):
    """A bare 'origin' with an ops-state branch, an _ops_state clone of it, and a repo root holding bot/ artifacts."""
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "ops-state", str(origin)], check=True)
    seed = tmp_path / "seed"
    subprocess.run(["git", "init", "-q", "-b", "ops-state", str(seed)], check=True)
    (seed / "README").write_text("ledger\n", encoding="utf-8")
    _git(seed, "add", "README")
    _git(seed, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "seed")
    _git(seed, "push", "-q", str(origin), "ops-state")
    root = tmp_path / "repo"
    (root / "bot" / "reports").mkdir(parents=True)
    (root / "bot" / "state.json").write_text('{"seen_event_ids": ["1"]}\n', encoding="utf-8")
    (root / "bot" / "batch-state.json").write_text("{}\n", encoding="utf-8")
    (root / "bot" / "reports" / "watch-1.md").write_text("report\n", encoding="utf-8")
    _seed_bot_package(root)
    subprocess.run(["git", "clone", "-q", "-b", "ops-state", str(origin), str(root / "_ops_state")], check=True)
    return origin, root


def test_durable_approval_pending_survives_cold_runner(monkeypatch, tmp_path):
    import yaml

    origin, root = _ops_fixture(tmp_path)
    state = {"items": {"54572": {"number": 54572, "title": "t", "state": "open", "labels": [],
                                  "updated_at": "2026-12-06T00:00:00Z", "comments": 0}},
             "baseline_at": "2026-12-06", "issue_number": 1, "seen_event_ids": [],
             "watch_numbers": [54572], "last_digest": "existing"}
    bw.write_json(root / "bot/state.json", state)
    assert bw._commit_ops_state(root, state_path=root / "bot/state.json")
    stale = tmp_path / "stale"
    (stale / "bot").mkdir(parents=True)
    subprocess.run(["git", "clone", "-q", "-b", "ops-state", str(origin), str(stale / "_ops_state")], check=True)
    monkeypatch.setattr(bw, "ROOT", root)
    monkeypatch.setattr(bw, "TRACKED", [54572])
    monkeypatch.setattr(bw, "SEARCHES", [])
    monkeypatch.setattr(bw, "snapshot_issue", lambda n: dict(state["items"][str(n)]))
    monkeypatch.setattr(bw, "conditional_events", lambda etag, *_: (304, etag, []))
    monkeypatch.setattr(bw, "_comments_all", lambda repo, number: _cmts((42, bw.OWNER, "/approve 54572 comment\napproved text")))
    monkeypatch.setattr(bw, "_leg_b_enabled", lambda: (True, "test"))
    posted = []
    path = "bot/receipts/upstream-write-54572-approval-42.json"

    def post(number, body):
        result = subprocess.run(["git", "--git-dir", str(origin), "show", f"ops-state:{path}"],
                                capture_output=True, text=True)
        assert result.returncode == 0, "remote pending receipt absent before POST"
        pending = json.loads(result.stdout)
        assert pending["status"] == "pending" and pending["approval_comment_id"] == 42
        posted.append((number, body))
        raise RuntimeError("lost response after accepted write")

    monkeypatch.setattr(bw, "post_upstream_comment", post)
    args = ["--state", str(root / "bot/state.json"), "--approve", "--durable-ops-state", "--no-issue"]
    with pytest.raises(RuntimeError, match="lost response"):
        bw.main(args)
    assert len(posted) == 1

    fresh = tmp_path / "cold"
    (fresh / "bot").mkdir(parents=True)
    subprocess.run(["git", "clone", "-q", "-b", "ops-state", str(origin), str(fresh / "_ops_state")], check=True)
    workflow = yaml.safe_load((Path(__file__).resolve().parents[1] / ".github/workflows/backlog-watch.yml").read_text())
    restore = next(s["run"] for s in workflow["jobs"]["watch"]["steps"] if s.get("name", "").startswith("Restore state and batch-state"))
    _workflow(restore, cwd=fresh, check=True)
    assert (fresh / path).exists()
    monkeypatch.setattr(bw, "ROOT", fresh)
    assert bw.main(["--state", str(fresh / "bot/state.json"), "--approve", "--durable-ops-state", "--no-issue"]) == 0
    assert len(posted) == 1
    _workflow(restore, cwd=stale, check=True)
    assert not (stale / path).exists()
    monkeypatch.setattr(bw, "ROOT", stale)
    assert bw.main(["--state", str(stale / "bot/state.json"), "--approve", "--durable-ops-state", "--no-issue"]) == 0
    assert len(posted) == 1


def test_durable_approval_does_not_post_if_pending_commit_fails(monkeypatch, tmp_path):
    env = _setup_offline_main(monkeypatch, tmp_path, gate_comments=_cmts((42, bw.OWNER, "/approve 54572 comment\ntext")))
    monkeypatch.setattr(bw, "_leg_b_enabled", lambda: (True, "test"))
    monkeypatch.setattr(bw, "remote_approval_ids", lambda root: set())
    monkeypatch.setattr(bw, "_commit_ops_state", lambda **kwargs: False)
    posted = []
    def post(*args):
        posted.append(args)
        raise AssertionError("upstream post should not run after durable commit failure")
    monkeypatch.setattr(bw, "post_upstream_comment", post)
    rc = bw.main(["--state", str(env["state_path"]), "--approve", "--durable-ops-state", "--no-issue"])
    assert rc != 0 and not posted


def test_durable_approval_rejects_malformed_local_receipt(monkeypatch, tmp_path):
    env = _setup_offline_main(monkeypatch, tmp_path, gate_comments=_cmts((42, bw.OWNER, "/approve 54572 comment\ntext")))
    (env["receipts_dir"] / "upstream-write-54572-approval-42.json").write_text("{")
    monkeypatch.setattr(bw, "_leg_b_enabled", lambda: (True, "test"))
    monkeypatch.setattr(bw, "remote_approval_ids", lambda root: set())
    monkeypatch.setattr(bw, "_commit_ops_state", lambda **kwargs: True)
    posted = []

    def post(*args):
        posted.append(args)
        raise AssertionError("malformed receipt must not authorize a post")

    monkeypatch.setattr(bw, "post_upstream_comment", post)
    assert bw.main(["--state", str(env["state_path"]), "--approve", "--durable-ops-state", "--no-issue"]) != 0
    assert not posted


def test_remote_approval_ids_rejects_malformed_receipt(tmp_path):
    origin, root = _ops_fixture(tmp_path)
    receipt = root / "_ops_state/bot/receipts/upstream-write-54572-approval-42.json"
    receipt.parent.mkdir(parents=True)
    receipt.write_text("{", encoding="utf-8")
    ops = root / "_ops_state"
    _git(ops, "add", "bot/receipts")
    _git(ops, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "malformed fixture")
    _git(ops, "push", "-q", "origin", "ops-state")
    with pytest.raises(RuntimeError, match="invalid committed approval receipt"):
        bw.remote_approval_ids(root)


@pytest.mark.parametrize("status", [None, "unknown"])
def test_durable_approval_rejects_unknown_receipt_status(tmp_path, status):
    origin, root = _ops_fixture(tmp_path)
    receipt = root / "bot/receipts/upstream-write-54572-approval-42.json"
    bw.write_json(receipt, {"approval_comment_id": 42, "status": status})
    with pytest.raises(RuntimeError, match="invalid local approval receipt"):
        bw.load_committed_approval_ids(receipt.parent, strict=True)
    target = root / "_ops_state/bot/receipts/upstream-write-54572-approval-42.json"
    bw.write_json(target, {"approval_comment_id": 42, "status": status})
    ops = root / "_ops_state"
    _git(ops, "add", "bot/receipts")
    _git(ops, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "unknown fixture")
    _git(ops, "push", "-q", "origin", "ops-state")
    with pytest.raises(RuntimeError, match="invalid approval receipt status"):
        bw.remote_approval_ids(root)


def test_remote_approval_ids_excludes_definite_denials(tmp_path):
    origin, root = _ops_fixture(tmp_path)
    receipts = root / "bot/receipts"
    bw.write_json(receipts / "upstream-write-1-approval-10.json", {"approval_comment_id": 10, "status": "pending"})
    bw.write_json(receipts / "upstream-write-2-approval-20.json", {"approval_comment_id": 20, "status": "denied"})
    assert bw._commit_ops_state(root)
    assert bw.remote_approval_ids(root) == {10}


def test_remote_denial_does_not_replace_local_pending_receipt(tmp_path):
    origin, root = _ops_fixture(tmp_path)
    receipt = root / "bot/receipts/upstream-write-54572-approval-10.json"
    bw.write_json(receipt, {"approval_comment_id": 10, "status": "denied"})
    assert bw._commit_ops_state(root)
    bw.write_json(receipt, {"approval_comment_id": 10, "status": "pending"})
    assert bw.remote_approval_ids(root) == set()
    assert json.loads(receipt.read_text())["status"] == "pending"


def test_remote_receipt_conflicting_with_local_identity_fails_closed(tmp_path):
    origin, root = _ops_fixture(tmp_path)
    receipt = root / "bot/receipts/upstream-write-54572-approval-10.json"
    bw.write_json(receipt, {"approval_comment_id": 10, "status": "posted"})
    assert bw._commit_ops_state(root)
    bw.write_json(receipt, {"approval_comment_id": 20, "status": "posted"})
    with pytest.raises(RuntimeError, match="could not reconcile approval receipt"):
        bw.remote_approval_ids(root)
    assert json.loads(receipt.read_text())["approval_comment_id"] == 20


def test_durable_approval_preserves_newer_remote_receipt(monkeypatch, tmp_path):
    origin, root = _ops_fixture(tmp_path)
    state = {"items": {"54572": {"number": 54572, "title": "t", "state": "open", "labels": [],
                                  "updated_at": "2026-12-06T00:00:00Z", "comments": 0}},
             "baseline_at": "2026-12-06", "issue_number": 1, "seen_event_ids": [],
             "watch_numbers": [54572], "last_digest": "existing"}
    bw.write_json(root / "bot/state.json", state)
    old_path = root / "bot/receipts/upstream-write-54572-approval-10.json"
    bw.write_json(old_path, {"approval_comment_id": 10, "status": "pending"})
    assert bw._commit_ops_state(root, state_path=root / "bot/state.json")
    bw.write_json(root / "bot/batch-state.json", {"stale": True})
    bw.write_json(old_path, {"approval_comment_id": 10, "status": "denied"})
    monkeypatch.setattr(bw, "ROOT", root)
    monkeypatch.setattr(bw, "TRACKED", [54572])
    monkeypatch.setattr(bw, "SEARCHES", [])
    monkeypatch.setattr(bw, "snapshot_issue", lambda n: dict(state["items"][str(n)]))
    monkeypatch.setattr(bw, "conditional_events", lambda etag, *_: (304, etag, []))
    monkeypatch.setattr(bw, "_comments_all", lambda repo, number: _cmts((42, bw.OWNER, "/approve 54572 comment\ntext")))
    monkeypatch.setattr(bw, "_leg_b_enabled", lambda: (True, "test"))
    monkeypatch.setattr(bw, "post_upstream_comment", lambda *args: {"id": 123, "url": "https://example.invalid/123", "created_at": "2026-01-01T00:00:00Z"})
    assert bw.main(["--state", str(root / "bot/state.json"), "--approve", "--durable-ops-state", "--no-issue"]) == 0
    persisted = json.loads(_bare(origin, "show", "ops-state:bot/receipts/upstream-write-54572-approval-10.json"))
    assert persisted["status"] == "pending"
    assert json.loads(_bare(origin, "show", "ops-state:bot/batch-state.json")) == {}


def test_general_ops_sync_preserves_remote_pending_over_stale_denial(tmp_path):
    origin, root = _ops_fixture(tmp_path)
    receipt = root / "bot/receipts/upstream-write-54572-approval-10.json"
    bw.write_json(receipt, {"approval_comment_id": 10, "status": "pending"})
    assert bw._commit_ops_state(root)
    bw.write_json(receipt, {"approval_comment_id": 10, "status": "denied"})
    assert bw._commit_ops_state(root)
    persisted = json.loads(_bare(origin, "show", "ops-state:bot/receipts/upstream-write-54572-approval-10.json"))
    assert persisted["status"] == "pending"


def test_durable_approval_stops_when_remote_receipts_are_unavailable(monkeypatch, tmp_path):
    env = _setup_offline_main(monkeypatch, tmp_path, gate_comments=_cmts((42, bw.OWNER, "/approve 54572 comment\ntext")))
    monkeypatch.setattr(bw, "_leg_b_enabled", lambda: (True, "test"))
    posted = []
    monkeypatch.setattr(bw, "post_upstream_comment", lambda *args: posted.append(args))
    assert bw.main(["--state", str(env["state_path"]), "--approve", "--durable-ops-state", "--no-issue"]) != 0
    assert not posted


def test_approval_preflight_failure_does_not_block_packet_leg(monkeypatch, tmp_path):
    env = _setup_offline_main(
        monkeypatch, tmp_path,
        gate_comments=_cmts((42, bw.OWNER, "/approve 54572 comment\ntext")),
        batch_comments={9: _cmts((911, bw.OWNER, "/packet 54572 approve"))},
        batch_state={"batches": {"9": {"packets": [54572]}}, "processed": {}},
    )
    monkeypatch.setattr(bw, "_leg_b_enabled", lambda: (True, "test"))
    posted = []
    monkeypatch.setattr(bw, "post_upstream_comment", lambda *args: posted.append(args))
    assert bw.main(["--state", str(env["state_path"]), "--approve", "--packets", "--durable-ops-state", "--no-issue"]) == 4
    assert not posted
    assert json.loads(env["batch_state_path"].read_text())["processed"]["54572"]["status"] == "approved"
    assert len(env["posted_private"]) == 1


def test_durable_approval_surfaces_terminal_commit_failure(monkeypatch, tmp_path, capsys):
    env = _setup_offline_main(monkeypatch, tmp_path, gate_comments=_cmts((42, bw.OWNER, "/approve 54572 comment\ntext")))
    monkeypatch.setattr(bw, "_leg_b_enabled", lambda: (True, "test"))
    monkeypatch.setattr(bw, "remote_approval_ids", lambda root: set())
    commits = iter([True, False])
    monkeypatch.setattr(bw, "_commit_ops_state", lambda **kwargs: next(commits))
    monkeypatch.setattr(bw, "post_upstream_comment", lambda *args: {"id": 123, "url": "https://example.invalid/123", "created_at": "2026-01-01T00:00:00Z"})
    assert bw.main(["--state", str(env["state_path"]), "--approve", "--durable-ops-state", "--no-issue"]) != 0
    assert "posted receipt not confirmed durable" in capsys.readouterr().err


@pytest.mark.parametrize("outcome", ["posted", "denied"])
def test_durable_approval_persists_terminal_status(monkeypatch, tmp_path, outcome):
    env = _setup_offline_main(monkeypatch, tmp_path, gate_comments=_cmts((42, bw.OWNER, "/approve 54572 comment\ntext")))
    monkeypatch.setattr(bw, "_leg_b_enabled", lambda: (True, "test"))
    monkeypatch.setattr(bw, "remote_approval_ids", lambda root: set())
    statuses = []
    path = env["receipts_dir"] / "upstream-write-54572-approval-42.json"
    monkeypatch.setattr(bw, "_commit_ops_state", lambda **kwargs: statuses.append(json.loads(path.read_text())["status"]) or True)

    def post(*args):
        if outcome == "denied":
            raise bw.UpstreamCredentialError("definite permission denial")
        return {"id": 123, "url": "https://example.invalid/123", "created_at": "2026-01-01T00:00:00Z"}

    monkeypatch.setattr(bw, "post_upstream_comment", post)
    assert bw.main(["--state", str(env["state_path"]), "--approve", "--durable-ops-state", "--no-issue"]) == 0
    assert statuses == ["pending", outcome]
    consumed = bw.load_committed_approval_ids(env["receipts_dir"])
    assert (42 in consumed) == (outcome == "posted")


def test_commit_ops_state_pushes_head_with_state_and_reports(tmp_path):
    origin, root = _ops_fixture(tmp_path)
    assert bw._commit_ops_state(root) is True
    shown = _bare(origin, "show", "ops-state:bot/state.json")
    assert '"seen_event_ids"' in shown
    assert _bare(origin, "show", "ops-state:bot/reports/watch-1.md") == "report"
    assert _git(root / "_ops_state", "rev-parse", "HEAD") == _bare(origin, "rev-parse", "ops-state")


def test_approval_receipt_commit_refuses_dirty_ledger_checkout(tmp_path):
    origin, root = _ops_fixture(tmp_path)
    dirty = root / "_ops_state/README"
    dirty.write_text("uncommitted work\n", encoding="utf-8")
    receipt = root / "bot/receipts/upstream-write-54572-approval-10.json"
    bw.write_json(receipt, {"approval_comment_id": 10, "status": "pending"})
    assert not bw._commit_ops_state(root, approval_receipt=receipt)
    assert dirty.read_text(encoding="utf-8") == "uncommitted work\n"
    assert "bot/receipts" not in _bare(origin, "ls-tree", "-r", "--name-only", "ops-state")


def test_commit_ops_state_recovers_from_a_push_conflict(tmp_path):
    origin, root = _ops_fixture(tmp_path)
    other = tmp_path / "other"
    subprocess.run(["git", "clone", "-q", "-b", "ops-state", str(origin), str(other)], check=True)
    (other / "other.txt").write_text("x\n", encoding="utf-8")
    _git(other, "add", "other.txt")
    _git(other, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "other writer")
    # The other writer lands between our pull and our push, once: the first push is rejected, the retry must rebase.
    hook = root / "_ops_state" / ".git" / "hooks" / "pre-push"
    marker = tmp_path / "fired"
    # pre-push runs at the root of the worktree; keep host paths out of sh.
    _executable(hook, '#!/bin/sh\n[ -e ../../fired ] && exit 0\n: > ../../fired\n'
                      'unset GIT_DIR GIT_WORK_TREE\ngit -C ../../other push -q origin ops-state\n')
    assert bw._commit_ops_state(root, retries=1, sleep=lambda s: None) is False  # without a retry the conflict is fatal
    marker.unlink()
    (other / "again.txt").write_text("y\n", encoding="utf-8")
    _git(other, "add", "again.txt")
    _git(other, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "other writer 2")
    assert bw._commit_ops_state(root, retries=3, sleep=lambda s: None) is True
    assert _bare(origin, "show", "ops-state:other.txt") == "x" and _bare(origin, "show", "ops-state:again.txt") == "y"
    assert _bare(origin, "show", "ops-state:bot/state.json").startswith("{")


def test_durable_commit_refreshes_a_concurrently_updated_batch_before_later_sync(tmp_path):
    import yaml

    origin, root = _ops_fixture(tmp_path)
    ops = root / "_ops_state"
    (ops / "bot").mkdir()
    (ops / "bot" / "batch-state.json").write_text('{"batches": {}}\n', encoding="utf-8")
    _git(ops, "add", "bot")
    _git(ops, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "initial batch state")
    _git(ops, "push", "-q", "origin", "ops-state")
    (root / "bot" / "batch-state.json").write_text('{"batches": {}}\n', encoding="utf-8")
    other = tmp_path / "other-batch-writer"
    subprocess.run(["git", "clone", "-q", "-b", "ops-state", str(origin), str(other)], check=True)
    newer = '{"batches": {"42": {"status": "new"}}}\n'
    (other / "bot" / "batch-state.json").write_text(newer, encoding="utf-8")
    _git(other, "add", "bot")
    _git(other, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "other batch")
    _git(other, "push", "-q", "origin", "ops-state")

    assert bw._commit_ops_state(root, sleep=lambda _: None)
    assert _bare(origin, "show", "ops-state:bot/batch-state.json") == newer.strip()
    # The following workflow sync copies from root/bot into the ledger checkout.
    # A stale root copy would silently overwrite the just-pulled batch.
    assert (root / "bot" / "batch-state.json").read_text(encoding="utf-8") == newer
    workflow = yaml.safe_load((Path(__file__).resolve().parent.parent / ".github" / "workflows" / "backlog-watch.yml").read_text(encoding="utf-8"))
    steps = workflow["jobs"]["watch"]["steps"]
    for name in ("Sync ledger artifacts into the ops-state checkout", "Commit ledger to ops-state (main stays clean)"):
        script = next(step["run"] for step in steps if step.get("name") == name)
        _workflow(script, cwd=root, check=True, env={"PYTHONPATH": str(Path(operations.__file__).parent)})
    assert _bare(origin, "show", "ops-state:bot/batch-state.json") == newer.strip()


def test_commit_ops_state_pushes_a_previously_committed_unpushed_head(tmp_path):
    # Durable means HEAD is on the remote, not merely committed: a nothing-to-commit run must still push.
    origin, root = _ops_fixture(tmp_path)
    ops = root / "_ops_state"
    (ops / "bot").mkdir()
    (ops / "bot" / "state.json").write_bytes((root / "bot" / "state.json").read_bytes())
    (ops / "bot" / "batch-state.json").write_text("{}\n", encoding="utf-8")
    (ops / "bot" / "reports").mkdir()
    (ops / "bot" / "reports" / "watch-1.md").write_text("report\n", encoding="utf-8")
    _git(ops, "add", "bot")
    _git(ops, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "local only")
    assert _git(ops, "rev-parse", "HEAD") != _bare(origin, "rev-parse", "ops-state")
    assert bw._commit_ops_state(root) is True
    assert _git(ops, "rev-parse", "HEAD") == _bare(origin, "rev-parse", "ops-state")


def test_commit_ops_state_fails_closed(tmp_path, capsys):
    assert bw._commit_ops_state(tmp_path / "no-such-root") is False  # absent ledger checkout
    assert "_ops_state" in capsys.readouterr().err
    origin, root = _ops_fixture(tmp_path)
    _git(root / "_ops_state", "remote", "set-url", "origin", str(tmp_path / "gone.git"))
    assert bw._commit_ops_state(root, retries=2, sleep=lambda s: None) is False  # push never lands
    assert "push" in capsys.readouterr().err


def test_commit_ops_state_rejects_a_remote_tip_that_is_not_the_local_head(tmp_path, capsys):
    # A push that is accepted but leaves the remote somewhere else is not durable; the hook moves the tip after every push.
    origin, root = _ops_fixture(tmp_path)
    hook = origin / "hooks" / "post-receive"
    _executable(hook,
        "#!/bin/sh\n"
        "t=$(git rev-parse refs/heads/ops-state^{tree}); p=$(git rev-parse refs/heads/ops-state)\n"
        "c=$(GIT_AUTHOR_NAME=x GIT_AUTHOR_EMAIL=x@x GIT_COMMITTER_NAME=x GIT_COMMITTER_EMAIL=x@x git commit-tree $t -p $p -m moved)\n"
        "git update-ref refs/heads/ops-state $c\n",
    )
    assert bw._commit_ops_state(root, retries=1, sleep=lambda s: None) is False  # a later attempt would fast-forward onto the moved tip and converge
    assert "push failed" in capsys.readouterr().err


def test_commit_ops_state_reports_add_and_commit_failures_and_backs_off_between_attempts(monkeypatch, tmp_path, capsys):
    origin, root = _ops_fixture(tmp_path)
    git_dir = root / "_ops_state" / ".git"
    (git_dir / "index.lock").write_text("", encoding="utf-8")  # a held index lock makes `git add` fail
    assert bw._commit_ops_state(root) is False
    assert "git add failed" in capsys.readouterr().err
    (git_dir / "index.lock").unlink()
    hook = git_dir / "hooks" / "pre-commit"
    _executable(hook, "#!/bin/sh\nexit 1\n")
    assert bw._commit_ops_state(root) is False
    assert "commit failed" in capsys.readouterr().err
    hook.unlink()
    _git(root / "_ops_state", "remote", "set-url", "origin", str(tmp_path / "gone.git"))
    monkeypatch.setattr(bw, "remote_approval_ids", lambda root: set())
    naps = []
    assert bw._commit_ops_state(root, retries=3, sleep=naps.append) is False
    assert naps == [3, 6]  # backs off between attempts, not after the last


def test_no_issue_flag_never_touches_the_watch_issue(monkeypatch, tmp_path):
    env = _setup_offline_main(monkeypatch, tmp_path, state_data={"issue_number": None, "baseline_at": "2026-01-01"})  # the harness seeds items, so this is the live path
    monkeypatch.setattr(bw, "conditional_events", lambda etag, *_: (200, '"e1"', [{"id": "9", "type": "WatchEvent"}]))

    def boom(*a, **k):
        raise AssertionError("watch issue API called under --no-issue")

    for name in ("find_watch_issue", "create_issue", "posted_event_ids", "posted_change_fingerprints", "comment_issue"):
        monkeypatch.setattr(bw, name, boom)
    assert bw.main(["--state", str(env["state_path"]), "--out", str(env["root"] / "bot" / "outbox"), "--no-issue"]) == 0  # the live (non-baseline) path reconciles the issue unless told not to


def test_no_issue_flag_posts_nothing_even_with_an_existing_issue_and_a_changed_item(monkeypatch, tmp_path):
    def run(extra):
        env = _setup_offline_main(monkeypatch, tmp_path / ("a" if extra else "b"), state_data={"issue_number": 42})
        fresh = {**json.loads(env["state_path"].read_text())["items"]["54572"], "state": "closed", "updated_at": "2026-12-07T00:00:00Z"}
        monkeypatch.setattr(bw, "snapshot_issue", lambda number: dict(fresh))
        event = {"id": "e1", "type": "IssuesEvent", "actor": {"login": "u"}, "payload": {"action": "closed", "issue": {"number": 54572, "title": "t"}}}
        monkeypatch.setattr(bw, "conditional_events", lambda etag, *_: (200, etag, [event]))
        calls = []
        monkeypatch.setattr(bw, "find_watch_issue", lambda: calls.append("find") or 42)
        monkeypatch.setattr(bw, "last_posted_key", lambda n: calls.append("key") or "f" * 64)
        monkeypatch.setattr(bw, "posted_event_ids", lambda n: calls.append("events") or set())
        monkeypatch.setattr(bw, "posted_change_fingerprints", lambda n: calls.append("prints") or set())
        monkeypatch.setattr(bw, "create_issue", lambda body: calls.append("create") or 99)
        monkeypatch.setattr(bw, "comment_issue", lambda num, body: calls.append("comment") or None)
        rc = _run_main(["backlog_watch.py", "--state", str(env["state_path"]), "--out", str(env["root"] / "bot" / "outbox")] + extra)
        return rc, calls
    rc, calls = run([])
    assert rc == 0 and "comment" in calls  # control: without the flag this exact scenario does post
    rc, calls = run(["--no-issue"])
    assert rc == 0 and calls == []


def test_pull_request_with_the_watch_title_is_never_the_watch_issue(monkeypatch):
    item = {"number": 8, "title": "Backlog watch — human review", "body": "x " + bw.digest_marker("a" * 64), "user": {"login": "github-actions[bot]", "type": "Bot"}, "pull_request": {"url": "u"}}
    monkeypatch.setattr(bw, "_run", lambda cmd, timeout=90: subprocess.CompletedProcess(cmd, 0, json.dumps([item]), ""))
    assert bw.find_watch_issue() is None


def test_render_links_keep_live_anchors_and_neutralize_escapes_to_existing_outside_files(tmp_path):
    rs = _load_render_site()
    out = tmp_path / "site"
    (out / "d").mkdir(parents=True)
    (tmp_path / "outside.html").write_text("exists outside the site", encoding="utf-8")  # a target that really exists, but not in the site
    (out / "d" / "live.html").write_text("ok", encoding="utf-8")
    (out / "d" / "p.html").write_text('<a href="live.html">LIVE</a> <a href="../../outside.html">ESC</a> <a href="?q=1">Q</a>', encoding="utf-8")
    rs.neutralize_dead_links(out)
    page = (out / "d" / "p.html").read_text(encoding="utf-8")
    assert '<a href="live.html">LIVE</a>' in page  # the live anchor keeps its own closing tag
    assert '<a href="../../outside.html">' not in page and "ESC" in page
    assert '<a href="?q=1">Q</a>' in page  # a query-only target is this page, not a dead file


def test_nested_anchor_closes_the_outer_one_like_a_browser_and_stays_well_formed(tmp_path):
    rs = _load_render_site()
    out = tmp_path / "site"
    out.mkdir()
    (out / "live.html").write_text("ok", encoding="utf-8")
    (out / "p.html").write_text('<a href="gone.html">A<a href="gone2.html">B</a>C</a><a href="gone.html">D<a href="live.html">E</a>F</a>', encoding="utf-8")
    rs.neutralize_dead_links(out)
    dead = '<span class="dead-link" title="not published on this site">'
    assert (out / "p.html").read_text(encoding="utf-8") == f'{dead}A</span>{dead}B</span>C</a>{dead}D</span><a href="live.html">E</a>F</a>'
    (out / "q.html").write_text('<a href="live.html">A<a href="gone.html">B</a>C</a>', encoding="utf-8")  # a live outer anchor is closed too, so the dead link is not clickable
    rs.neutralize_dead_links(out)
    assert (out / "q.html").read_text(encoding="utf-8") == f'<a href="live.html">A</a>{dead}B</span>C</a>'


def test_a_directory_named_index_html_fails_the_render_instead_of_dropping_the_landing_page(tmp_path):
    rs = _load_render_site()
    ledger, out = tmp_path / "ledger", tmp_path / "site"
    (ledger / "d").mkdir(parents=True)
    (out / "d" / "index.html").mkdir(parents=True)  # a rendered path that collides with the landing page
    (out / "d" / "index.html" / "x.html").write_text("x", encoding="utf-8")
    with pytest.raises(OSError):
        rs.render_dir_indexes(ledger, out)


def test_commit_ops_state_aborts_rebase_and_restores_clean_head_on_conflict(tmp_path):
    origin, root = _ops_fixture(tmp_path)
    other = tmp_path / "other"
    subprocess.run(["git", "clone", "-q", "-b", "ops-state", str(origin), str(other)], check=True)
    receipt_rel = "bot/receipts/upstream-write-54572-approval-42.json"
    (other / receipt_rel).parent.mkdir(parents=True, exist_ok=True)
    (other / receipt_rel).write_text('{"approval_comment_id": 42, "status": "posted"}\n', encoding="utf-8")
    _git(other, "add", receipt_rel)
    _git(other, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "remote posted")
    _git(other, "push", "-q", "origin", "ops-state")

    local_receipt = root / receipt_rel
    local_receipt.parent.mkdir(parents=True, exist_ok=True)
    local_receipt.write_text('{"approval_comment_id": 42, "status": "pending"}\n', encoding="utf-8")
    ops = root / "_ops_state"
    orig_head = _git(ops, "rev-parse", "HEAD").strip()

    assert bw._commit_ops_state(root, approval_receipt=local_receipt, retries=2, sleep=lambda _: None) is False
    assert not (ops / ".git" / "rebase-merge").exists()
    assert not (ops / ".git" / "rebase-apply").exists()
    assert _git(ops, "status", "--porcelain", "--untracked-files=all") == ""
    assert _git(ops, "rev-parse", "HEAD").strip() == orig_head

    # Also verify TimeoutExpired during pull/push rolls back the local approval commit cleanly.
    real_run = subprocess.run
    def timeout_on_pull(cmd, **kw):
        if "pull" in cmd:
            raise subprocess.TimeoutExpired(cmd, 120)
        return real_run(cmd, **kw)
    local_receipt2 = root / "bot/receipts/upstream-write-54572-approval-43.json"
    local_receipt2.write_text('{"approval_comment_id": 43, "status": "pending"}\n', encoding="utf-8")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(subprocess, "run", timeout_on_pull)
        assert bw._commit_ops_state(root, approval_receipt=local_receipt2, retries=1, sleep=lambda _: None) is False
    assert _git(ops, "status", "--porcelain", "--untracked-files=all") == ""
    assert _git(ops, "rev-parse", "HEAD").strip() == orig_head


def test_workflow_sync_reconciles_remote_receipts_and_commit_retries_rebase_failure(tmp_path):
    import yaml

    origin, root = _ops_fixture(tmp_path)
    receipt_rel = "bot/receipts/upstream-write-54572-approval-10.json"
    bw.write_json(root / receipt_rel, {"approval_comment_id": 10, "status": "pending"})
    assert bw._commit_ops_state(root)

    bw.write_json(root / receipt_rel, {"approval_comment_id": 10, "status": "denied"})
    workflow = yaml.safe_load((Path(__file__).resolve().parents[1] / ".github/workflows/backlog-watch.yml").read_text())
    steps = workflow["jobs"]["watch"]["steps"]
    sync_script = next(s["run"] for s in steps if s.get("name", "").startswith("Sync ledger artifacts"))
    commit_script = next(s["run"] for s in steps if s.get("name", "").startswith("Commit ledger to ops-state"))

    env = {"PYTHONPATH": str(Path(operations.__file__).parent)}
    _workflow(sync_script, cwd=root, env=env, check=True)
    synced = json.loads((root / "_ops_state" / receipt_rel).read_text(encoding="utf-8"))
    assert synced["status"] == "pending", "workflow sync must not overwrite remote pending receipt with stale denial"

    other = tmp_path / "other"
    subprocess.run(["git", "clone", "-q", "-b", "ops-state", str(origin), str(other)], check=True)
    (other / "bot" / "state.json").write_text('{"conflict": "remote"}\n', encoding="utf-8")
    _git(other, "add", "bot/state.json")
    _git(other, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "remote conflict")
    _git(other, "push", "-q", "origin", "ops-state")
    (root / "_ops_state" / "bot" / "state.json").write_text('{"conflict": "local"}\n', encoding="utf-8")
    stubs = tmp_path / "bin"
    stubs.mkdir()
    _executable(stubs / "sleep", "#!/bin/sh\nexit 0\n")
    proc = _workflow(commit_script, cwd=root, stubs=stubs)
    assert proc.returncode != 0
    assert "retrying after rebase" in proc.stderr
    assert "failed after 3" in proc.stderr
    assert not (root / "_ops_state" / ".git" / "rebase-merge").exists()


def test_find_watch_issue_rejects_malformed_and_repeated_pages(monkeypatch):
    monkeypatch.setattr(bw, "_run", lambda cmd, timeout=90: subprocess.CompletedProcess(cmd, 0, '{"message":"err"}', ""))
    with pytest.raises(RuntimeError, match="expected a JSON list"):
        bw.find_watch_issue()

    monkeypatch.setattr(bw, "_run", lambda cmd, timeout=90: subprocess.CompletedProcess(cmd, 0, '[{"number": true}]', ""))
    with pytest.raises(RuntimeError, match="invalid issue number"):
        bw.find_watch_issue()

    page = [{"number": i, "title": "other", "user": {"login": "someone"}} for i in range(1, 101)]
    monkeypatch.setattr(bw, "_run", lambda cmd, timeout=90: subprocess.CompletedProcess(cmd, 0, json.dumps(page), ""))
    with pytest.raises(RuntimeError, match="repeated an earlier page"):
        bw.find_watch_issue()


def test_post_upstream_comment_uses_json_stdin(monkeypatch):
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        seen["input"] = kw.get("input")
        return subprocess.CompletedProcess(
            cmd, 0, stdout=json.dumps({"id": 7, "html_url": "https://example.invalid/7", "created_at": "2026-12-06T00:00:00Z"}), stderr=""
        )

    monkeypatch.setattr(subprocess, "run", fake_run)
    res = bw.post_upstream_comment(54572, "hello body")
    assert res["id"] == 7
    assert "--input" in seen["cmd"] and "-" in seen["cmd"]
    assert not any(str(arg).startswith("body=") for arg in seen["cmd"])
    assert json.loads(seen["input"]) == {"body": "hello body"}


def test_verify_uses_sys_executable_and_handles_timeout(monkeypatch, tmp_path):
    monkeypatch.setattr(bw, "ROOT", tmp_path)
    seen_cmds = []

    def fake_run(cmd, **kw):
        seen_cmds.append(cmd)
        raise subprocess.TimeoutExpired(cmd, 300)

    monkeypatch.setattr(subprocess, "run", fake_run)
    receipts = bw.verify()
    assert seen_cmds and seen_cmds[0][0] == sys.executable
    assert receipts["proto"]["exit"] == -1
    assert "timed out" in receipts["proto"]["signal"].lower()


def test_batch_prep_table_columns_and_stdin_issue_creation(monkeypatch, tmp_path):
    import batch_prep as bp
    monkeypatch.setattr(bp, "ROOT", tmp_path)

    packets = [{
        "number": 54572, "title": "fuzzy edit", "kind": "issue", "priority": "P1",
        "author": "alice", "recommendation": "draft",
    }]
    body = bp.render_issue_body(packets, "2026-12-06T00:00:00Z", "bot/batches/b.md")
    table_lines = [ln for ln in body.splitlines() if ln.startswith("|")]
    assert len(table_lines) == 3
    counts = [len([c for c in ln.strip("|").split("|")]) for ln in table_lines]
    assert counts == [5, 5, 5], f"markdown table column mismatch: {counts}"

    calls = []
    monkeypatch.setattr(bp, "STATE_PATH", tmp_path / "batch-state.json")
    monkeypatch.setattr(bp, "fetch_issue", lambda n: {"number": n, "title": "t", "state": "open", "body": "b", "user": {"login": "a"}, "labels": []})
    monkeypatch.setattr(bp, "assess", lambda iss: {**packets[0], "number": iss["number"], "labels": [], "fix_shape": "s", "stack_heavy": False, "has_repro": False, "has_patch_hint": False})

    def fake_run(cmd, **kw):
        calls.append((cmd, kw.get("input")))
        result = {"login": "owner"} if cmd[2] == "user" else []
        if "POST" in cmd:
            result = {**json.loads(kw["input"]), "number": 99, "html_url": "https://example.invalid/99",
                      "user": {"login": "owner"}, "state": "open"}
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(result), stderr="")

    monkeypatch.setattr(bp, "_run", fake_run)
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess(a[0], 0, "", ""))
    monkeypatch.setattr(sys, "argv", ["batch_prep.py", "--numbers", "54572", "--out", str(tmp_path / "batches")])
    assert bp.main() == 0
    post_cmd, post_stdin = calls[-1]
    assert "--input" in post_cmd and "-" in post_cmd
    assert not any(str(arg).startswith("body=") for arg in post_cmd)
    payload = json.loads(post_stdin)
    assert payload["assignees"] == [bp.OWNER] and "54572" in payload["body"]

    # Also verify the default search path (without --numbers) consumes operations.search()'s list[int].
    monkeypatch.setattr(bp.operations, "search", lambda run_fn, q: [99999])
    monkeypatch.setattr(sys, "argv", ["batch_prep.py", "--no-issue", "--out", str(tmp_path / "batches2")])
    assert bp.main() == 0
    saved = json.loads((tmp_path / "batch-state.json").read_text(encoding="utf-8"))
    assert "99999" in saved["processed"]



def test_directory_named_like_a_page_is_skipped_not_read(tmp_path):
    rs = _load_render_site()
    out = tmp_path / "site"
    (out / "d" / "folder.html").mkdir(parents=True)  # a directory with a page-like name must be skipped, not read
    (out / "p.html").write_text('<a href="gone.html">A</a>', encoding="utf-8")
    rs.neutralize_dead_links(out)
    assert 'class="dead-link"' in (out / "p.html").read_text(encoding="utf-8")


def _baseline_main(monkeypatch, tmp_path, committer, *, body=None):
    env = _setup_offline_main(monkeypatch, tmp_path, state_data={"items": {}, "issue_number": 1, "baseline_at": None})
    monkeypatch.setattr(bw, "snapshot", lambda nums: {})
    monkeypatch.setattr(bw, "_commit_ops_state", committer)
    monkeypatch.setattr(bw, "already_posted", lambda n, key: False)
    posted = []
    monkeypatch.setattr(bw, "comment_issue", lambda n, b: posted.append(b))
    if body is not None:
        monkeypatch.setattr(bw, "render_markdown", lambda digest: body)
    return env, posted


def test_baseline_events_stay_unseen_when_the_ops_state_commit_fails(monkeypatch, tmp_path, capsys):
    env, _ = _baseline_main(monkeypatch, tmp_path, lambda *a, **k: False)
    env["state_path"].write_text(json.dumps({"items": {}, "etag": '"old"', "seen_event_ids": ["7"], "issue_number": 1}), encoding="utf-8")
    original = json.loads(env["state_path"].read_text(encoding="utf-8"))
    monkeypatch.setattr(bw, "snapshot", lambda nums: {"54572": {"number": 54572, "title": "new"}})
    monkeypatch.setattr(bw, "conditional_events", lambda etag, *_: (200, '"e2"', [{"id": "101"}, {"id": "102"}]))
    rc = bw.main(["--state", str(env["state_path"]), "--out", str(env["root"] / "bot" / "outbox"), "--baseline", "--no-issue", "--durable-ops-state"])
    assert rc == 4
    assert "ops-state" in capsys.readouterr().err
    saved = json.loads(env["state_path"].read_text(encoding="utf-8"))
    assert saved == original  # snapshot, etag and seen all revert, or the retry gets a 304 and the events are lost


def test_baseline_events_are_marked_seen_after_the_commit_succeeds(monkeypatch, tmp_path):
    seen_at_commit = []
    def committer(root=None, **k):
        seen_at_commit.append(json.loads(env["state_path"].read_text(encoding="utf-8"))["seen_event_ids"])
        return True
    env, _ = _baseline_main(monkeypatch, tmp_path, committer)
    monkeypatch.setattr(bw, "conditional_events", lambda etag, *_: (200, '"e2"', [{"id": "101"}, {"id": "102"}]))
    rc = bw.main(["--state", str(env["state_path"]), "--out", str(env["root"] / "bot" / "outbox"), "--baseline", "--no-issue", "--durable-ops-state"])
    assert rc == 0
    assert seen_at_commit == [["101", "102"]]  # the committed candidate already carries the marks
    assert json.loads(env["state_path"].read_text(encoding="utf-8"))["seen_event_ids"] == ["101", "102"]


def test_a_304_baseline_does_not_commit_or_push(monkeypatch, tmp_path):
    calls = []
    env, _ = _baseline_main(monkeypatch, tmp_path, lambda *a, **k: calls.append(1) or True)
    rc = bw.main(["--state", str(env["state_path"]), "--out", str(env["root"] / "bot" / "outbox"), "--baseline", "--no-issue", "--durable-ops-state"])
    assert rc == 0 and calls == []


def test_truncated_report_is_durable_before_the_issue_points_at_it(monkeypatch, tmp_path):
    big = "x" * 70000
    for ok in (False, True):
        env, posted = _baseline_main(monkeypatch, tmp_path / str(ok), lambda *a, ok=ok, **k: ok, body=big)
        monkeypatch.setattr(bw, "conditional_events", lambda etag, *_: (304, etag, []))
        rc = bw.main(["--state", str(env["state_path"]), "--out", str(env["root"] / "bot" / "outbox"), "--baseline", "--durable-ops-state"])
        saved = json.loads(env["state_path"].read_text(encoding="utf-8"))
        assert rc == (0 if ok else 4)  # 4 is the documented "not durable, retry whole" exit code
        assert bool(posted) is ok  # a truncation note naming an unpersisted report must never be posted
        assert bool(saved.get("last_posted_digest_sha")) is ok
        if ok:
            assert len(posted[0]) <= bw._GITHUB_BODY_LIMIT


def test_watch_workflow_runs_the_watcher_with_durable_ops_state():
    import yaml
    wf = yaml.safe_load((Path(__file__).resolve().parent.parent / ".github" / "workflows" / "backlog-watch.yml").read_text(encoding="utf-8"))
    step = next(s for s in wf["jobs"]["watch"]["steps"] if s.get("name", "").startswith("Watch backlog"))
    assert "--durable-ops-state" in step["run"]
    assert step["env"]["GH_TOKEN"] == "${{ secrets.GITHUB_TOKEN }}"  # the existing auth path, not a new one


def test_no_change_poll_leaves_state_json_byte_identical(monkeypatch, tmp_path):
    import datetime as real_dt

    env = _setup_offline_main(monkeypatch, tmp_path, state_data={"last_digest": "a" * 64, "etag": '"etag-1"'})
    ticks = iter(range(10_000))

    class _Clock(real_dt.datetime):  # every poll reads a different second, as two real polls would
        @classmethod
        def now(cls, tz=None):
            return real_dt.datetime(2026, 1, 1, tzinfo=tz) + real_dt.timedelta(seconds=next(ticks) * 31)

    monkeypatch.setattr(bw.datetime, "datetime", _Clock)
    monkeypatch.setattr(bw, "snapshot_issue", lambda n: json.loads(env["state_path"].read_text(encoding="utf-8"))["items"][str(n)])
    args = ["--state", str(env["state_path"]), "--out", str(env["root"] / "bot" / "outbox"), "--no-issue"]
    assert bw.main(args) == 0  # first poll normalises the fixture to a stable state
    before = env["state_path"].read_bytes()
    assert bw.main(args) == 0
    assert env["state_path"].read_bytes() == before


# ---- item 4: render_site tightening ------------------------------------------------------------

def _render(tmp_path, monkeypatch, files: dict[str, str]):
    rs = _load_render_site()
    if any(c in name for name in files for c in '<>"'):
        # NTFS cannot store these POSIX names. Keep the original names at the
        # renderer boundary and encode only the fixture's directory entries.
        to_disk = str.maketrans('<>"', '＜＞＂')
        from_disk = str.maketrans('＜＞＂', '<>"')
        base = tmp_path

        class LedgerPath(type(base)):
            def __fspath__(self):
                rel = self.relative_to(base)
                return str(base / str(rel).translate(to_disk))

            def _entries(self, entries):
                for entry in entries:
                    yield type(self)(base / str(entry.relative_to(base)).translate(from_disk))

            def iterdir(self):
                return self._entries(Path(os.fspath(self)).iterdir())

            def rglob(self, pattern):
                return self._entries(Path(os.fspath(self)).rglob(pattern))

        tmp_path = LedgerPath(base)
        monkeypatch.setattr(rs, "Path", LedgerPath)
    ledger = tmp_path / "ledger"
    files = {"index.html": "<h1>hub</h1>", **files}  # the root hub is required to publish
    for name, text in files.items():
        (ledger / name).parent.mkdir(parents=True, exist_ok=True)
        (ledger / name).write_text(text, encoding="utf-8")
    out = tmp_path / "site"
    monkeypatch.setattr(sys, "argv", ["render_site.py", "--ledger", str(ledger), "--out", str(out)])
    assert rs.main() == 0
    return out


def test_directory_index_escapes_filenames_as_text(tmp_path, monkeypatch):
    out = _render(tmp_path, monkeypatch, {"d/a&b<i>x.md": "# t\n", "d/q\"'z.md": "# t\n"})
    listing = (out / "d" / "index.html").read_text(encoding="utf-8")
    assert "<i>" not in listing and "a&amp;b&lt;i&gt;x" in listing
    from html.parser import HTMLParser

    class _Links(HTMLParser):
        def __init__(self):
            super().__init__()
            self.hrefs = []

        def handle_starttag(self, tag, attrs):
            if tag == "a":
                self.hrefs.append(dict(attrs).get("href"))

    links = _Links()
    links.feed(listing)
    assert sorted(h for h in links.hrefs if h and h.endswith(".html") and h != "../index.html") == sorted(["a%26b%3Ci%3Ex.html", "q%22%27z.html"])  # whole decoded targets, no attribute break-out


def test_links_to_dot_dot_prefixed_files_are_kept_but_escapes_are_neutralized(tmp_path, monkeypatch):
    out = _render(tmp_path, monkeypatch, {
        "..notes.md": "# n\n",
        "index.html": '<a href="..notes.html">keep</a> <a href="../outside.html">out</a> <a href="..">up</a>',
    })
    hub = (out / "index.html").read_text(encoding="utf-8")
    assert 'href="..notes.html"' in hub  # a file whose name merely starts with ".." is inside the site
    assert 'href="../outside.html"' not in hub and 'href=".."' not in hub


def test_directory_listing_escapes_folder_labels_and_dead_directory_links_are_neutralized(tmp_path, monkeypatch):
    out = _render(tmp_path, monkeypatch, {
        "d/<b>x/inner.md": "# t\n",
        "index.html": '<a href="ghostdir/">gd</a> <a href="ghostdir">gd2</a> <a href="d/">ok</a>',
    })
    listing = (out / "d" / "index.html").read_text(encoding="utf-8")
    assert "<b>" not in listing and "&lt;b&gt;x/" in listing  # the folder label is text, not markup
    hub = (out / "index.html").read_text(encoding="utf-8")
    assert "ghostdir" not in re.findall(r'href="([^"]*)"', hub) and 'href="ghostdir' not in hub  # no such directory is published
    assert 'href="d/"' in hub  # a published directory (generated index) stays a link


def test_standalone_html_without_a_source_is_not_published(tmp_path, monkeypatch):
    out = _render(tmp_path, monkeypatch, {
        "index.html": "<h1>hub</h1>",  # the hand-written hub is the one allowed pass-through
        "ghost.html": "<script>alert(1)</script>",
        "ghost.html.html": "<script>alert(2)</script>",
        "GHOST2.HTML": "<script>alert(3)</script>",
        "report.md": "# live\n",
        "report.html": "<p>stale twin</p>",
    })
    assert (out / "index.html").read_text(encoding="utf-8") == "<h1>hub</h1>"
    for name in ("ghost.html", "ghost.html.html", "GHOST2.HTML"):
        assert not (out / name).exists(), name
    assert "stale twin" not in (out / "report.html").read_text(encoding="utf-8")  # the markdown twin renders, whatever the sort order


def test_links_to_unpublished_targets_are_neutralized_in_every_quote_shape(tmp_path, monkeypatch):
    out = _render(tmp_path, monkeypatch, {
        "NAV.md": "# nav\n\n[ok](other.md) [dead](kernel/missing.json) [asset](pic.png)\n",
        "other.md": "# other\n",
        "index.html": "<a href='gone.html'>sq</a> <a href=gone2.html>uq</a> <A HREF=\"gone3.json.html\">up</A> <a href=\"other.html#frag\">keep</a> <a href=\"https://example.com/x\">ext</a> <a href=\"gone4.html\" />sc</a>",
    })
    nav = (out / "NAV.html").read_text(encoding="utf-8")
    assert 'href="other.html"' in nav
    assert 'href="kernel/missing' not in nav and 'href="pic.png"' not in nav
    assert "dead" in nav and "asset" in nav  # the link text survives, the link does not
    hub = (out / "index.html").read_text(encoding="utf-8")
    for dead in ("gone.html", "gone2.html", "gone3.json.html", "gone4.html"):  # gone4: a self-closed <a/> is still a link in browsers
        assert dead not in re.findall(r'href=["\']?([^"\'\s>]+)', hub, re.I), dead
    assert "sq" in hub and "uq" in hub and "up" in hub
    assert 'href="other.html#frag"' in hub and 'href="https://example.com/x"' in hub


def test_site_workflow_skips_only_when_the_live_site_already_publishes_the_tip():
    import yaml

    site = yaml.safe_load((Path(__file__).resolve().parent.parent / ".github" / "workflows" / "site.yml").read_text(encoding="utf-8"))
    steps = site["jobs"]["build"]["steps"]
    deploy_steps = site["jobs"]["deploy"]["steps"]
    uses = [s.get("uses", "") for s in steps]
    render = next(i for i, s in enumerate(steps) if s.get("name", "").startswith("Render site"))
    upload = next(i for i, u in enumerate(uses) if u.startswith("actions/upload-pages-artifact"))
    assert render < upload
    assert not any(u.startswith("actions/cache") for u in uses) and "cache-mode" not in site["jobs"]["build"]
    gate = next(step for step in deploy_steps if step.get("id") == "gate")["run"]
    assert 'github.event_name }}" != "workflow_run"' in gate  # pushes and manual runs always redeploy
    assert ".github.io\" ]" in gate
    assert "tip.txt" in gate and '&& live=$(' in gate and "|| true" not in gate and '!= "${{ needs.build.outputs.key }}"' in gate
    assert "tip.txt" in steps[render]["run"] and "steps.tip.outputs.key" in steps[render]["run"]  # published with the site


def _site_gate(tmp_path, event, key, live, curl_rc=0):
    import yaml

    site = yaml.safe_load((Path(__file__).resolve().parent.parent / ".github" / "workflows" / "site.yml").read_text(encoding="utf-8"))
    run = next(s for s in site["jobs"]["deploy"]["steps"] if s.get("id") == "gate")["run"]
    run = run.replace("${{ github.event_name }}", event).replace("${{ needs.build.outputs.key }}", key)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    _executable(bin_dir / "curl",
        '#!/bin/bash\nwhile [ $# -gt 0 ]; do [ "$1" = -o ] && out="$2"; last="$1"; shift; done\n'
        'echo "$last" >> urls\nprintf %s "$FAKE_LIVE" > "$out"\nexit "$CURL_RC"\n')
    gh_out = tmp_path / "out"
    gh_out.write_text("", encoding="utf-8")
    env = {"FAKE_LIVE": live, "CURL_RC": str(curl_rc), "GITHUB_OUTPUT": gh_out.name, "RUNNER_TEMP": ".", "GITHUB_RUN_ID": "1", "GITHUB_RUN_ATTEMPT": "1",
           "GITHUB_REPOSITORY": "alice/the-elephant", "GITHUB_REPOSITORY_OWNER": "alice"}
    _workflow(run, cwd=tmp_path, stubs=bin_dir, env=env, check=True)
    assert (tmp_path / "urls").is_file()
    return gh_out.read_text(encoding="utf-8").strip()


def test_site_gate_skips_only_a_poll_whose_live_tip_matches(tmp_path):
    key = "site-abc-def"
    assert _site_gate(tmp_path, "workflow_run", key, key) == "deploy=false"
    assert _site_gate(tmp_path, "workflow_run", key, "site-old-tip") == "deploy=true"
    assert _site_gate(tmp_path, "push", key, key) == "deploy=true"  # pushes and manual runs always deploy
    assert _site_gate(tmp_path, "workflow_dispatch", key, key) == "deploy=true"
    assert _site_gate(tmp_path, "workflow_run", key, key, curl_rc=18) == "deploy=true"  # truncated fetch is a failed fetch
    assert "https://alice.github.io/the-elephant/tip.txt" in (tmp_path / "urls").read_text(encoding="utf-8")


def test_site_gate_rechecks_live_tip_after_an_older_deploy_finishes(tmp_path):
    newer, older = "site-new-engine-new-ledger", "site-old-engine-old-ledger"
    assert _site_gate(tmp_path, "workflow_run", newer, newer) == "deploy=false"
    # The newer run must execute its decision after the older deploy releases
    # the lock, not while that older deploy is still waiting or running.
    assert _site_gate(tmp_path, "workflow_run", newer, older) == "deploy=true"


def test_site_job_guard_admits_only_trusted_triggers():
    import yaml

    site = yaml.safe_load((Path(__file__).resolve().parent.parent / ".github" / "workflows" / "site.yml").read_text(encoding="utf-8"))
    expr = site["jobs"]["build"]["if"]

    def allowed(event, ref="main", conclusion="success", head="main"):
        ctx = {"github.event_name": event, "github.ref_name": ref, "github.event.repository.default_branch": "main",
               "github.event.workflow_run.conclusion": conclusion if event == "workflow_run" else "",  # empty outside workflow_run
               "github.event.workflow_run.head_branch": head if event == "workflow_run" else ""}
        py = re.sub(r"github(?:\.\w+)+", lambda m: f"ctx[{m.group(0)!r}]", expr).replace("&&", " and ").replace("||", " or ")
        return eval(py, {"ctx": ctx})  # noqa: S307 - evaluating our own workflow expression in a test

    assert allowed("push") and allowed("workflow_dispatch") and allowed("push", ref="ops-state")
    assert not allowed("workflow_dispatch", ref="feature/x") and not allowed("push", ref="feature/x")
    assert allowed("workflow_run") and not allowed("workflow_run", conclusion="failure") and not allowed("workflow_run", head="feature/x")


def test_dependency_contract_is_declared_in_requirements_txt_and_used_by_ci():
    root = Path(__file__).resolve().parent.parent
    declared = {re.split(r"[<>=!~\s]", line.strip(), maxsplit=1)[0].lower() for line in (root / "requirements.txt").read_text(encoding="utf-8").splitlines() if line.strip() and not line.startswith("#")}
    assert {"pytest", "pyyaml", "ruamel.yaml", "markdown", "bleach"} <= declared
    assert any("  requirements.txt" in p.read_text(encoding="utf-8")
               for p in (root / "checks/pins").glob("*.sha256"))
    assert "pip install -q -r requirements.txt" in (root / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")


def test_commit_ops_state_persists_the_selected_state_path_not_the_default(tmp_path):
    origin, root = _ops_fixture(tmp_path)
    custom = tmp_path / "custom-state.json"
    custom.write_text('{"seen_event_ids": ["101"]}\n', encoding="utf-8")
    assert bw._commit_ops_state(root, state_path=custom) is True
    assert '"101"' in _bare(origin, "show", "ops-state:bot/state.json")


def test_main_hands_its_state_path_to_the_ops_state_commit(monkeypatch, tmp_path):
    got = []
    env, _ = _baseline_main(monkeypatch, tmp_path, lambda *a, **k: got.append(k.get("state_path")) or True)
    monkeypatch.setattr(bw, "conditional_events", lambda etag, *_: (200, '"e2"', [{"id": "101"}]))
    assert bw.main(["--state", str(env["state_path"]), "--out", str(env["root"] / "bot" / "outbox"), "--baseline", "--no-issue", "--durable-ops-state"]) == 0
    assert got == [env["state_path"]]


def test_a_foreign_bot_never_becomes_the_watch_issue_but_the_owner_still_can(monkeypatch):
    marker = "x " + bw.digest_marker("a" * 64)
    owner = bw._WATCH_REPO.split("/", 1)[0]
    mk = lambda n, login, typ: {"number": n, "title": "Backlog watch — human review", "body": marker, "user": {"login": login, "type": typ}}
    serve = lambda items: monkeypatch.setattr(bw, "_run", lambda cmd, timeout=90: subprocess.CompletedProcess(cmd, 0, json.dumps(items), ""))
    serve([mk(1, "attacker-app[bot]", "Bot")])
    assert bw.find_watch_issue() is None
    serve([mk(1, "attacker-app[bot]", "Bot"), mk(2, owner, "User")])
    assert bw.find_watch_issue() == 2


def test_recovered_owner_issue_body_counts_as_the_newest_post_so_it_is_not_reposted(monkeypatch):
    key = "b" * 64
    owner = bw._WATCH_REPO.split("/", 1)[0]
    body = "digest\n\n" + bw.digest_marker(key) + "\n"
    def serve(login):
        issue = {"comments": 0, "body": body, "user": {"login": login, "type": "User"}}
        monkeypatch.setattr(bw, "_run", lambda cmd, timeout=90: subprocess.CompletedProcess(cmd, 0, json.dumps(issue if cmd[-1].endswith("/9") else []), ""))
    serve(owner)
    assert bw.already_posted(9, key) is True
    serve(owner + "-sibling")  # a human lookalike's body never suppresses a real transition
    assert bw.already_posted(9, key) is False


def test_dead_link_filter_keeps_cdata_and_comments_verbatim(tmp_path, monkeypatch):
    out = _render(tmp_path, monkeypatch, {"index.html": "<svg><![CDATA[hello world]]></svg><!-- note --><a href='gone.html'>x</a>"})
    hub = (out / "index.html").read_text(encoding="utf-8")
    assert "<![CDATA[hello world]]>" in hub and "<!-- note -->" in hub and 'href="gone.html"' not in hub and "href='gone.html'" not in hub


def test_links_to_a_published_directory_survive_without_a_trailing_slash(tmp_path, monkeypatch):
    out = _render(tmp_path, monkeypatch, {"index.html": "<a href='bot'>b</a> <a href='bot/'>b2</a> <a href='nope'>n</a>", "bot/x.md": "# x\n"})
    hub = (out / "index.html").read_text(encoding="utf-8")
    assert "href='bot'" in hub and "href='bot/'" in hub and "href='nope'" not in hub


def test_site_deploy_runs_in_its_own_job_after_the_artifact_is_finalized():
    # Behaviour seen live (run 48854486207, 48854955668): deploy-pages in the same job as the upload queried the
    # artifact list ~0.4 s after finalisation, found 0 artifacts and failed; a rerun then found 2 and failed again.
    import yaml

    site = yaml.safe_load((Path(__file__).resolve().parent.parent / ".github" / "workflows" / "site.yml").read_text(encoding="utf-8"))
    build, deploy = site["jobs"]["build"], site["jobs"].get("deploy")
    assert not any(st.get("uses", "").startswith("actions/deploy-pages") for st in build["steps"])
    assert deploy is not None and deploy["needs"] == "build"
    assert [st.get("uses") for st in deploy["steps"]] == [None, None, "actions/deploy-pages@v4"]
    assert build["outputs"]["key"] == "${{ steps.tip.outputs.key }}"
    assert build["steps"][0]["with"]["ref"] == "${{ github.event.repository.default_branch }}"
    assert deploy["environment"]["name"] == "github-pages"
    assert "environment" not in build  # one deployment record per run, created by the job that deploys
    # Builds are serialised in `pages`; deploys need their own queue so an older build's deploy cannot land after a newer one.
    assert deploy["concurrency"] == {"group": "pages-deploy", "cancel-in-progress": False}


def test_deploy_skips_a_superseded_build_and_rejects_bad_lookups(tmp_path):
    # Behavioural: run the real freshness step with a fake `gh`. Job start order is not guaranteed, so an older build must not land last.
    import yaml

    site = yaml.safe_load((Path(__file__).resolve().parent.parent / ".github" / "workflows" / "site.yml").read_text(encoding="utf-8"))
    fresh = next(step for step in site["jobs"]["deploy"]["steps"] if step.get("id") == "fresh")
    assert "steps.fresh.outputs.fresh == 'true'" in site["jobs"]["deploy"]["steps"][-1]["if"]
    gh = tmp_path / "gh"
    _executable(gh, '#!/bin/sh\ncase "$*" in *ops-state*) [ -n "$FAKE_OPS" ] && echo "$FAKE_OPS" || exit 1;; *) [ -n "$FAKE_MAIN" ] && echo "$FAKE_MAIN" || exit 1;; esac\n')

    built_ops, built_main = "a" * 40, "b" * 40

    def run(ops, main, ref="main"):
        out = tmp_path / "out"
        out.write_text("")
        env = {"GITHUB_OUTPUT": out.name, "GITHUB_REPOSITORY": "o/r", "GITHUB_REF_NAME": ref,
               "BUILT_OPS": built_ops, "BUILT_SHA": built_main, "DEFAULT": "main", "FAKE_OPS": ops, "FAKE_MAIN": main}
        result = _workflow(fresh["run"], cwd=tmp_path, stubs=tmp_path, env=env)
        return result.returncode, out.read_text().strip()

    assert run(built_ops, built_main) == (0, "fresh=true")
    assert run("c" * 40, built_main) == (0, "fresh=false")
    assert run(built_ops, "c" * 40) == (0, "fresh=false")
    assert run(built_ops, "c" * 40, ref="ops-state") == (0, "fresh=false")
    for ops, main in [("", built_main), (built_ops, ""), ("null", built_main), (built_ops, "broken")]:
        rc, output = run(ops, main)
        assert rc != 0 and "fresh=true" not in output


def test_tip_decision_is_made_under_the_deploy_lock():
    import yaml

    site = yaml.safe_load((Path(__file__).resolve().parent.parent / ".github" / "workflows" / "site.yml").read_text(encoding="utf-8"))
    build = site["jobs"]["build"]
    deploy = site["jobs"]["deploy"]
    # If a newer run skips in build, an already-pending older deploy can still
    # overwrite the matching live tip after the newer run has finished.
    assert not any(step.get("id") == "gate" for step in build["steps"])
    gate = next(i for i, step in enumerate(deploy["steps"]) if step.get("id") == "gate")
    release = next(i for i, step in enumerate(deploy["steps"]) if step.get("uses", "").startswith("actions/deploy-pages"))
    assert gate < release
    assert deploy["concurrency"]["group"] == "pages-deploy"


def test_ci_surfaces_failed_and_missing_instruments_without_blocking(tmp_path):
    import yaml

    workflow = yaml.safe_load((Path(__file__).resolve().parent.parent / ".github" / "workflows" / "backlog-watch.yml").read_text(encoding="utf-8"))
    step = next(s for s in workflow["jobs"]["verify"]["steps"] if s.get("name") == "Summarize verification instruments")
    upload = next(s for s in workflow["jobs"]["verify"]["steps"] if s.get("name") == "Upload verify receipts")
    assert step["if"] == upload["if"] == "always()"
    receipts = tmp_path / "receipts.json"
    summary = tmp_path / "summary"
    env = {"RECEIPTS_FILE": receipts.name, "GITHUB_STEP_SUMMARY": summary.name}

    def run(values):
        receipts.write_text(json.dumps(values), encoding="utf-8")
        summary.write_text("", encoding="utf-8")
        result = _workflow(step["run"], cwd=tmp_path, env=env)
        assert result.returncode == 0
        return result.stdout, summary.read_text(encoding="utf-8")

    green = {name: {"exit": 0} for name in ("proto", "read-restore", "wasi-case-table")}
    output, text = run(green)
    assert "::warning" not in output
    assert all(name in text for name in green)
    output, text = run({"proto": {"exit": 1}, "read-restore": {"exit": 0}})
    assert "::warning" in output and "proto" in output and "wasi-case-table" in output
    assert "proto" in text and "wasi-case-table" in text
    output, _ = run({**green, "proto": {"exit": False}})
    assert "::warning" in output and "proto" in output
    receipts.unlink()
    result = _workflow(step["run"], cwd=tmp_path, env=env)
    assert result.returncode != 0 and "::error::" in result.stdout
    assert all(name in result.stdout for name in green)
    receipts.write_text("{", encoding="utf-8")
    result = _workflow(step["run"], cwd=tmp_path, env=env)
    assert result.returncode != 0 and "::error::" in result.stdout


@pytest.mark.parametrize("heading", ["Expected behavior", "Actual behavior"])
def test_batch_expected_or_actual_behavior_alone_is_not_reproduction(heading):
    from bot import batch_prep

    issue = {"number": 1, "title": "queue update", "kind": "issue", "labels": [],
             "author": "contributor", "body": f"## {heading}\nA queue result."}
    packet = batch_prep.assess(issue)
    assert not packet["has_repro"] and not packet["plugin_ready"]
    assert packet["recommendation"] == "human read required"
    issue["body"] = "## Steps to reproduce\nOpen a document."
    assert batch_prep.assess(issue)["has_repro"]


def test_batch_reads_comments_beyond_thousand(monkeypatch):
    from types import SimpleNamespace

    def fetch(args):
        page = int(args[-1].rsplit("=", 1)[1])
        return SimpleNamespace(stdout=json.dumps([{"id": n} for n in range((page - 1) * 100, min(page * 100, 1027))]))

    monkeypatch.setattr(bp, "_run", fetch)
    comments = bp._comments_all("owner/repo", 1)
    assert len(comments) == 1027 and comments[-1]["id"] == 1026


def test_freshness_is_checked_after_live_tip_probe(tmp_path):
    import yaml

    site = yaml.safe_load((Path(__file__).resolve().parent.parent / ".github" / "workflows" / "site.yml").read_text(encoding="utf-8"))
    steps = site["jobs"]["deploy"]["steps"]
    gate = next(i for i, step in enumerate(steps) if step.get("id") == "gate")
    fresh = next(i for i, step in enumerate(steps) if step.get("id") == "fresh")
    deploy = next(i for i, step in enumerate(steps) if step.get("uses", "").startswith("actions/deploy-pages"))
    assert gate < fresh and fresh + 1 == deploy
    assert "steps.gate.outputs.deploy == 'true'" in steps[fresh]["if"]

    ops, main, newer = "a" * 40, "b" * 40, "c" * 40
    tip = tmp_path / "main"
    tip.write_text(main)
    curl = tmp_path / "curl"
    _executable(curl, f"#!/bin/sh\nprintf '%s' '{newer}' > main\nexit 1\n")
    gh = tmp_path / "gh"
    _executable(gh, f'#!/bin/sh\ncase "$*" in *ops-state*) echo {ops};; *) cat main;; esac\n')
    output = tmp_path / "out"
    output.write_text("")
    env = {"GITHUB_OUTPUT": output.name, "RUNNER_TEMP": ".",
           "GITHUB_RUN_ID": "1", "GITHUB_RUN_ATTEMPT": "1", "GITHUB_REPOSITORY": "alice/the-elephant",
           "GITHUB_REPOSITORY_OWNER": "alice", "BUILT_OPS": ops, "BUILT_SHA": main, "DEFAULT": "main"}
    gate_script = steps[gate]["run"].replace("${{ github.event_name }}", "push").replace("${{ needs.build.outputs.key }}", "site-key")
    _workflow(gate_script, cwd=tmp_path, stubs=tmp_path, env=env, check=True)
    assert tip.read_text() == newer
    _workflow(steps[fresh]["run"], cwd=tmp_path, stubs=tmp_path, env=env, check=True)
    assert output.read_text().splitlines() == ["deploy=true", "fresh=false"]


def test_freshness_lookup_failure_never_authorizes_a_stale_deployment(tmp_path):
    import yaml

    site = yaml.safe_load((Path(__file__).resolve().parent.parent / ".github" / "workflows" / "site.yml").read_text(encoding="utf-8"))
    fresh = next(step for step in site["jobs"]["deploy"]["steps"] if step.get("id") == "fresh")
    gh = tmp_path / "gh"
    _executable(gh, "#!/bin/sh\nexit 1\n")
    out = tmp_path / "output"
    out.write_text("", encoding="utf-8")
    env = {"GITHUB_OUTPUT": out.name, "GITHUB_REPOSITORY": "o/r",
           "GITHUB_REF_NAME": "main", "BUILT_OPS": "o1", "BUILT_SHA": "m1", "DEFAULT": "main"}
    result = _workflow(fresh["run"], cwd=tmp_path, stubs=tmp_path, env=env)
    assert result.returncode != 0
    assert "fresh=true" not in out.read_text(encoding="utf-8")


@pytest.fixture
def reload_bw(monkeypatch):
    import importlib

    def load(repo):
        for name in ("GITHUB_REPOSITORY", "ELEPHANT_REPOSITORY"):
            monkeypatch.delenv(name, raising=False)
        if repo:
            monkeypatch.setenv("GITHUB_REPOSITORY", repo)
        return importlib.reload(bw)

    yield load
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    importlib.reload(bw)


def test_repo_and_owner_follow_the_running_repository_and_default_to_the_maintainer(reload_bw, monkeypatch):
    mod = reload_bw(None)
    assert (mod.PRIVATE_REPO, mod.OWNER) == ("c0wb0yp0tat0/the-elephant", "c0wb0yp0tat0")

    mod = reload_bw("someone/the-elephant")
    assert (mod.PRIVATE_REPO, mod.OWNER, mod._WATCH_REPO) == ("someone/the-elephant",) * 1 + ("someone", "someone/the-elephant")
    calls = []

    def fake_run(cmd, **kw):
        calls.append((cmd, kw.get("input")))
        return subprocess.CompletedProcess(cmd, 0, stdout='{"number": 5}', stderr="")

    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    assert mod.create_issue("b") == 5
    mod.comment_issue(5, "c")
    assert calls[0][0][2] == "repos/someone/the-elephant/issues" and json.loads(calls[0][1])["assignees"] == ["someone"]
    assert calls[1][0][2] == "repos/someone/the-elephant/issues/5/comments"
    assert all("c0wb0yp0tat0" not in " ".join(c[0]) + (c[1] or "") for c in calls)


def test_packet_and_approval_scans_read_the_running_repository(reload_bw, monkeypatch, tmp_path):
    mod = reload_bw("someone/the-elephant")
    seen = []
    monkeypatch.setattr(mod, "_comments_all", lambda repo, number: seen.append(repo) or [])
    mod.scan_packets(tmp_path / "batch-state.json")
    mod.parse_packet_comments([{"id": 1, "user": {"login": "c0wb0yp0tat0"}, "body": "x"}])
    assert set(seen) <= {"someone/the-elephant"}
    assert mod.parse_packet_comments.__defaults__ == ("someone",)


def test_batch_prep_follows_the_running_repository(monkeypatch):
    import importlib
    monkeypatch.setenv("GITHUB_REPOSITORY", "someone/the-elephant")
    mod = importlib.reload(bp)
    try:
        assert mod.PRIVATE_REPO == "someone/the-elephant" and mod.OWNER == "someone"
        src = Path(mod.__file__).read_text(encoding="utf-8")
        assert "c0wb0yp0tat0" not in src.split("PRIVATE_REPO =", 1)[1].split("ROOT =", 1)[1]
    finally:
        monkeypatch.setenv("GITHUB_REPOSITORY", "c0wb0yp0tat0/the-elephant")
        importlib.reload(bp)


def test_search_resumes_page_and_splits_over_platform_limit():
    # Behaviour and fixture adapted from xngg1021's fix/audit-p0-p3 (cbc1619).
    import datetime as dt
    from types import SimpleNamespace
    day = dt.datetime.now(dt.timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0) - dt.timedelta(days=2)
    rows = [(day + dt.timedelta(seconds=i * 120), i + 1) for i in range(1003)]
    calls, cursor = [], {}
    interrupt = True

    def api(cmd):
        nonlocal interrupt
        q = next(v for v in cmd if v.startswith("q="))
        start, end = re.search(r"created:(\S+)\.\.(\S+)", q).groups()
        ids = [i for t, i in rows if dt.datetime.fromisoformat(start) <= t <= dt.datetime.fromisoformat(end)]
        page = int(next(v[5:] for v in cmd if v.startswith("page=")))
        calls.append((start, end, page))
        fail = interrupt and page == 3
        if fail:
            interrupt = False
        return SimpleNamespace(stdout=json.dumps({"total_count": len(ids), "incomplete_results": fail,
                                                  "items": [{"number": i} for i in ids[(page - 1) * 100:page * 100]]}))

    query = "repo:sample/ledger is:open created:>=" + day.date().isoformat()
    with pytest.raises(RuntimeError, match="incomplete"):
        operations.search(api, query, cursor)
    assert cursor["truncated"] and not cursor["complete"]
    stopped, count = calls[-1], len(calls)
    cursor = json.loads(json.dumps(cursor))
    assert operations.search(api, query, cursor) == list(range(1, 1004))
    assert calls[count] == stopped
    assert cursor["complete"] and not cursor["truncated"] and cursor["result_count"] == 1003


def test_comments_are_read_past_the_tenth_page():
    from types import SimpleNamespace

    def api(cmd):
        page = int(cmd[-1].rsplit("=", 1)[1])
        return SimpleNamespace(stdout=json.dumps([{"id": i} for i in range((page - 1) * 100, min(page * 100, 1027))]))

    assert len(operations.comments(api, "sample/project", 4)) == 1027


def test_comment_pagination_rejects_malformed_and_repeated_pages():
    from types import SimpleNamespace

    with pytest.raises(RuntimeError, match="non-list"):
        operations.comments(lambda _: SimpleNamespace(stdout="{}"), "sample/project", 4)
    with pytest.raises(RuntimeError, match="invalid comment ID"):
        operations.comments(lambda _: SimpleNamespace(stdout='[{"id": null}]'), "sample/project", 4)
    calls = []

    def repeated(cmd):
        calls.append(cmd)
        if len(calls) > 2:
            raise AssertionError("pagination did not reject the repeated page")
        return SimpleNamespace(stdout=json.dumps([{"id": i} for i in range(100)]))

    with pytest.raises(RuntimeError, match="duplicate"):
        operations.comments(repeated, "sample/project", 4)


def test_failed_search_keeps_its_cursor_and_a_finished_one_leaves_no_state_churn(monkeypatch, tmp_path):
    env = _setup_offline_main(monkeypatch, tmp_path, state_data={"baseline_at": "2026-01-01"})
    monkeypatch.setattr(bw, "SEARCHES", ["is:issue"])
    args = ["--state", str(env["state_path"]), "--out", str(env["root"] / "bot" / "outbox"), "--no-issue"]
    before = json.loads(env["state_path"].read_text())

    def failing(query, cursor=None):
        cursor.update(query=query, complete=False, pending=[{"start": 1, "end": 2, "page": 3, "read": []}], numbers=[7])
        raise RuntimeError("incomplete results")

    monkeypatch.setattr(bw, "search_numbers", failing)
    with pytest.raises(RuntimeError, match="incomplete"):
        bw.main(args)
    saved = json.loads(env["state_path"].read_text())
    assert list(saved["search_cursors"].values())[0]["pending"][0]["page"] == 3
    assert {k: v for k, v in saved.items() if k != "search_cursors"} == before

    seen = []

    def resuming(query, cursor=None):
        seen.append(dict(cursor))
        cursor.update(complete=True, truncated=False)
        return []

    monkeypatch.setattr(bw, "search_numbers", resuming)
    assert bw.main(args) == 0
    assert seen[0]["pending"][0]["page"] == 3  # resumed from the saved cursor
    assert "search_cursors" not in json.loads(env["state_path"].read_text())


def test_failed_search_persists_cursor_for_a_new_runner(monkeypatch, tmp_path):
    env = _setup_offline_main(monkeypatch, tmp_path, state_data={"baseline_at": "2026-01-01"})
    gitcase = tmp_path / "gitcase"
    gitcase.mkdir()
    origin, _ = _ops_fixture(gitcase)
    subprocess.run(["git", "clone", "-q", "-b", "ops-state", str(origin), str(env["root"] / "_ops_state")], check=True)
    monkeypatch.setattr(bw, "SEARCHES", ["is:issue"])

    def failing(query, cursor=None):
        cursor.update(query=query, complete=False, pending=[{"start": 1, "end": 2, "page": 3, "read": []}], numbers=[7])
        raise RuntimeError("incomplete results")

    monkeypatch.setattr(bw, "search_numbers", failing)
    args = ["--state", str(env["state_path"]), "--out", str(env["root"] / "bot" / "outbox"), "--no-issue", "--durable-ops-state"]
    with pytest.raises(RuntimeError, match="incomplete"):
        bw.main(args)
    restored = json.loads(_bare(origin, "show", "ops-state:bot/state.json"))
    assert list(restored["search_cursors"].values())[0]["pending"][0]["page"] == 3
    env["state_path"].write_text(json.dumps(restored), encoding="utf-8")
    seen = []

    def resuming(query, cursor=None):
        seen.append(dict(cursor))
        cursor.update(complete=True)
        return []

    monkeypatch.setattr(bw, "search_numbers", resuming)
    assert bw.main(args) == 0
    assert seen[0]["pending"][0]["page"] == 3


def test_failed_search_reports_cursor_persistence_failure(monkeypatch, tmp_path, capsys):
    env = _setup_offline_main(monkeypatch, tmp_path)
    before = json.loads(env["state_path"].read_text())
    monkeypatch.setattr(bw, "SEARCHES", ["is:issue"])

    def failing(query, cursor=None):
        cursor.update(query=query, complete=False, pending=[{"page": 2}])
        raise RuntimeError("incomplete results")

    monkeypatch.setattr(bw, "search_numbers", failing)
    monkeypatch.setattr(bw, "_commit_ops_state", lambda **kwargs: False)
    args = ["--state", str(env["state_path"]), "--no-issue", "--durable-ops-state"]
    with pytest.raises(RuntimeError, match="incomplete"):
        bw.main(args)
    assert json.loads(env["state_path"].read_text()) == before
    assert "cursor could not be persisted" in capsys.readouterr().err


def test_events_follow_next_page_and_fail_on_a_later_page_error(monkeypatch):
    calls = []
    second_status = [200]

    def api(cmd, **kwargs):
        calls.append(cmd)
        page = 2 if "page=2" in cmd[3] else 1
        if page == 1:
            response = 'HTTP/2 200 OK\nETag: "first"\nLink: <https://api.github.com/next>; rel="next"\n\n'
            response += json.dumps([{"id": str(i)} for i in range(100)])
        else:
            response = f'HTTP/2 {second_status[0]} result\n\n' + json.dumps([{"id": "older"}])
        return subprocess.CompletedProcess(cmd, 0, response, "")

    monkeypatch.setattr(bw.subprocess, "run", api)
    status, etag, events = bw.conditional_events('"old"')
    assert status == 200 and etag == '"first"'
    assert len(events) == 101 and events[-1]["id"] == "older"
    assert any("If-None-Match" in arg for arg in calls[0])
    assert not any("If-None-Match" in arg for arg in calls[1])
    second_status[0] = 503
    assert bw.conditional_events('"old"') == (503, '"first"', [])
    second_status[0] = 304
    with pytest.raises(RuntimeError, match="unexpected 304"):
        bw.conditional_events('"old"')


def test_events_retention_gap_reconciles_snapshots_and_reports_limit(monkeypatch, tmp_path):
    poll = bw.conditional_events
    env = _setup_offline_main(monkeypatch, tmp_path, state_data={"seen_event_ids": ["old"]})
    monkeypatch.setattr(bw, "conditional_events", poll)
    fresh = json.loads(env["state_path"].read_text())["items"]["54572"]
    fresh["state"] = "closed"
    monkeypatch.setattr(bw, "snapshot_issue", lambda number: dict(fresh))

    def api(cmd, **kwargs):
        page = int(cmd[3].rsplit("page=", 1)[1])
        link = 'Link: <https://api.github.com/next>; rel="next"\n' if page < 3 else ""
        rows = [{"id": f"{page}-{i}", "type": "WatchEvent"} for i in range(99)]
        return subprocess.CompletedProcess(cmd, 0, f'HTTP/2 200 OK\nETag: "new"\n{link}\n' + json.dumps(rows), "")

    monkeypatch.setattr(bw.subprocess, "run", api)
    assert not poll(None, {"3-98"})[2].retention_gap
    out = env["root"] / "bot" / "outbox"
    assert bw.main(["--state", str(env["state_path"]), "--out", str(out), "--no-issue"]) == 0
    saved = json.loads(env["state_path"].read_text())
    digest = json.loads((out / "latest.json").read_text())
    assert saved["items"]["54572"]["state"] == "closed"
    assert {change["type"] for change in digest["changes"]} >= {"event_gap", "state"}
    assert "older individual events may be unrecoverable" in bw.render_markdown(digest)
