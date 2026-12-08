"""Recovery tests use brand-new workspaces and a real Git remote for the ledger."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from types import SimpleNamespace

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import backlog_watch as watch
import operations

ENGINE = Path(__file__).resolve().parents[1]


def git(directory, *args):
    return subprocess.check_output(["git", "-C", str(directory), *args], text=True).strip()


def steps(name):
    doc = yaml.safe_load((ENGINE / ".github/workflows/backlog-watch.yml").read_text())
    return next(s["run"] for s in doc["jobs"]["watch"]["steps"] if s.get("name", "").startswith(name))


@pytest.mark.parametrize("after_confirmation", [1, 2])
def test_lost_runner_reconciles_remote_decisions_and_persists_once(tmp_path, monkeypatch, after_confirmation):
    remote, seed = tmp_path / "ledger.git", tmp_path / "seed"
    git(tmp_path, "init", "--bare", "--initial-branch=ops-state", str(remote))
    git(tmp_path, "clone", str(remote), str(seed))
    issue = {"number": 77, "title": "readme", "state": "open", "labels": [], "updated_at": "2026-01-01",
             "comments": 0, "last_comment_id": None}
    watch.write_json(seed / "bot/state.json", {"items": {"77": issue}, "baseline_at": "2026-01-01",
                     "issue_number": 7, "seen_event_ids": [], "watch_numbers": [77]})
    watch.write_json(seed / "bot/batch-state.json", {"batches": {"8": {"packets": [77, 78]}}, "processed": {}})
    watch.write_json(seed / "bot/receipts/earlier.json", {"seed": True})
    git(seed, "add", "bot")
    git(seed, "-c", "user.name=test", "-c", "user.email=test@example.invalid", "commit", "-m", "seed")
    git(seed, "push", "origin", "HEAD:ops-state")
    initial = git(remote, "rev-parse", "ops-state")
    issued = {7: [], 8: [{"id": 31, "user": {"login": watch.OWNER},
                         "body": "/packet 77 approve\n/packet 78 hold"}]}
    counterfeit = {"batch_issue": 8, "comment_id": 31, "command_index": 1, "number": 78, "action": "hold"}
    issued[8].append({"id": 32, "user": {"login": "observer"}, "body": watch.packet_confirmation_body(counterfeit, "hold")})
    monkeypatch.setenv("ELEPHANT_CONFIRMATION_AUTHOR", "github-actions[bot]")
    monkeypatch.setattr(watch, "TRACKED", [77])
    monkeypatch.setattr(watch, "SEARCHES", [])
    monkeypatch.setattr(watch, "_comments_all", lambda repo, number: list(issued[number]))
    monkeypatch.setattr(watch, "gh_json", lambda args: {"user": {"login": watch.OWNER}, "body": ""})
    monkeypatch.setattr(watch, "snapshot_issue", lambda number: dict(issue, updated_at="2026-01-02"))
    events = [{"id": "43", "type": "IssuesEvent", "payload": {"issue": {"number": 77}}}]
    monkeypatch.setattr(watch, "conditional_events", lambda etag: (200, "tag", events))
    packet_posts = 0

    def post(number, body):
        nonlocal packet_posts
        issued[number].append({"id": 100 + sum(map(len, issued.values())), "body": body,
                               "user": {"login": "github-actions[bot]"}})
        if number == 8:
            packet_posts += 1
            if packet_posts == after_confirmation:
                raise ConnectionError("runner stopped after GitHub accepted the confirmation")
    monkeypatch.setattr(watch, "comment_issue", post)

    def runner(name):
        directory = tmp_path / name
        (directory / "bot").mkdir(parents=True)
        git(directory, "clone", "--branch", "ops-state", str(remote), "_ops_state")
        subprocess.run(["bash", "-c", steps("Restore state")], cwd=directory, check=True)
        assert (directory / "bot/receipts/earlier.json").is_file()
        monkeypatch.setattr(watch, "ROOT", directory)
        monkeypatch.setattr(watch, "REPORTS_DIR", directory / "bot/reports")
        assert watch.main(["--state", str(directory / "bot/state.json"), "--out", str(directory / "bot/outbox"),
                           "--packets"]) == 0
        outputs = directory / "outputs"
        subprocess.run(["bash", "-c", steps("Persist operational state")], cwd=directory, check=True,
                       env=dict(os.environ, GITHUB_RUN_ID="27", GITHUB_OUTPUT=str(outputs)))
        return dict(line.split("=", 1) for line in outputs.read_text().splitlines())

    with pytest.raises(ConnectionError):
        runner("interrupted")
    assert git(remote, "rev-parse", "ops-state") == initial
    first = runner("empty-runner")
    assert first == {"changed": "true", "ledger_sha": git(remote, "rev-parse", "ops-state")}
    assert first["ledger_sha"] != initial
    assert [len(issued[7]), packet_posts] == [1, 2]
    records = json.loads(git(remote, "show", "ops-state:bot/batch-state.json"))["processed"]
    assert records["77"]["packet_command_ids"] == ["8:31:0:77"]
    assert records["78"]["packet_command_ids"] == ["8:31:1:78"]
    clean = runner("second-empty-runner")
    assert clean == {"changed": "false", "ledger_sha": first["ledger_sha"]}
    issued[8].append({"id": 401, "user": {"login": watch.OWNER}, "body": "/packet 77 approve"})
    later = runner("new-owner-decision")
    assert later["ledger_sha"] != clean["ledger_sha"]
    assert packet_posts == 3 and len(issued[7]) == 1
    receipt = json.loads(git(remote, "show", "ops-state:bot/receipts/packet-confirmation-8-401-0-77.json"))
    assert receipt["command_id"] == "8:401:0:77" and receipt["status"] == "posted"


def test_search_resumes_page_and_splits_over_platform_limit():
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


def test_comment_count_includes_eleventh_page_and_log_bytes_are_verified(tmp_path):
    def api(cmd):
        page = int(cmd[-1].rsplit("=", 1)[1])
        return SimpleNamespace(stdout=json.dumps([{"id": i} for i in range((page - 1)*100, min(page*100, 1027))]))
    comments = operations.comments(api, "sample/project", 4)
    assert [len(comments), comments[-1]["id"]] == [1027, 1026]
    (tmp_path / "logs").mkdir()
    logs = {}
    for name in operations.REQUIRED:
        data = (name + " passed\n").encode()
        digest = hashlib.sha256(data).hexdigest()
        (tmp_path / "logs" / (digest + ".log")).write_bytes(data)
        logs[name] = {"exit": 0, "signal": data.decode().strip(), "log_sha256": digest}
    operations.validate_instruments(logs, tmp_path)
    with pytest.raises(ValueError, match="required instrument"):
        operations.validate_instruments(dict(logs, proto={"exit": None}), tmp_path)
    (tmp_path / "logs" / (digest + ".log")).write_text("changed")
    with pytest.raises(ValueError, match="digest"):
        operations.validate_instruments(logs, tmp_path)


def test_legacy_unmarked_confirmation_is_attributed_only_to_its_source(tmp_path, monkeypatch):
    batch, comment = 8, 200
    source = {"batch_issue": batch, "comment_id": comment, "number": 70, "action": "hold", "command_index": 0}
    marked = watch.packet_confirmation_body(source, "hold")
    body = marked.split("\n\n", 1)[0]
    old = {"batch_issue": batch, "packet_comment_id": comment, "status": "pending",
           "body_sha256": hashlib.sha256(body.encode()).hexdigest()}
    monkeypatch.setattr(watch, "ROOT", tmp_path)
    watch.write_json(watch.packet_receipt_path(batch, comment), old)
    def entry(i, actor, text):
        return {"id": i, "user": {"login": actor}, "body": text}
    comments = [entry(200, watch.OWNER, "/packet 70 hold"), entry(201, "observer", body),
                entry(250, watch.OWNER, "/packet 70 hold"), entry(251, watch.OWNER, body)]
    monkeypatch.setattr(watch, "_comments_all", lambda *args: comments)
    assert not watch.packet_confirmation_exists(batch, marked, source)
    comments.insert(2, entry(203, "github-actions[bot]", body))
    assert watch.packet_confirmation_exists(batch, marked, source)
