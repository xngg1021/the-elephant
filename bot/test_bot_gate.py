"""Offline gate tests for the bot loop (no network, no gh, no ark)."""
from __future__ import annotations

import copy
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import backlog_watch as bw  # noqa: E402
import batch_prep as bp  # noqa: E402
import decisions  # noqa: E402


def _run_main(args):
    old = sys.argv
    sys.argv = args
    try:
        return bw.main()
    finally:
        sys.argv = old


def _cmts(*pairs):
    return [{"id": cid, "user": {"login": user}, "body": body} for cid, user, body in pairs]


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
    monkeypatch.setattr(bw, "search_numbers", lambda q, cursor=None: [])
    monkeypatch.setattr(bw, "conditional_events", lambda etag: (304, etag, []))

    gate_cmts = gate_comments or []
    batch_cmts = batch_comments or {}

    def fake_comments_all(repo: str, number: int) -> list[dict]:
        if repo == bw.UPSTREAM:
            return []
        assert repo == bw.PRIVATE_REPO
        if number == 1:
            return list(gate_cmts)
        return list(batch_cmts.get(number, []))

    monkeypatch.setattr(bw, "_comments_all", fake_comments_all)

    monkeypatch.setenv("ELEPHANT_CONFIRMATION_AUTHOR", bw.OWNER)
    posted_private: list[tuple[int, str]] = []
    monkeypatch.setattr(bw, "comment_issue", lambda num, body: posted_private.append((num, body)))

    return {
        "root": repo_root,
        "state_path": state_path,
        "batch_state_path": batch_state_path,
        "receipts_dir": repo_root / "bot" / "receipts",
        "posted_private": posted_private,
    }


def test_packet_parse_owner_only_valid_actions():
    comments = _cmts(
        (1, bw.OWNER, "/packet 54572 approve\n/packet 72269 stack"),
        (2, "someone-else", "/packet 116673 approve"),
        (3, bw.OWNER, "/packet nope approve\n/packet 9999 bogus\nplain text"),
    )
    out = bw.parse_packet_comments(comments)
    assert out == [
        {"number": 54572, "action": "approve", "comment_id": 1},
        {"number": 72269, "action": "stack", "comment_id": 1},
    ]


def test_packet_scan_consumed_ids_filtered(monkeypatch, tmp_path):
    st = tmp_path / "batch-state.json"
    st.write_text(json.dumps({"batches": {"9": {"packets": [54572]}}}), encoding="utf-8")
    monkeypatch.setattr(bw, "_comments_all", lambda repo, number: _cmts((77, bw.OWNER, "/packet 54572 approve")))
    assert bw.scan_packets(st, set()) == [
        {"number": 54572, "action": "approve", "comment_id": 77, "batch_issue": 9, "command_index": 0}
    ]
    assert bw.scan_packets(st, {77}) == []



def test_packet_crash_after_post_does_not_duplicate(monkeypatch, tmp_path):
    """Post landed but the process died before the durable write: no second post."""
    comments = {9: _cmts((911, bw.OWNER, "/packet 54572 approve"))}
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
    comments[9].append({"id": 1000, "user": {"login": bw.OWNER},
                        "body": env["posted_private"][0][1]})
    assert _run_main(args) == 0
    assert len(env["posted_private"]) == 1, "confirmation duplicated after crash"
    bst = json.loads(env["batch_state_path"].read_text())
    assert bst["processed"]["54572"]["packet_comment_ids"] == [911]


def test_packet_older_verb_does_not_replay_over_newer(monkeypatch, tmp_path):
    """Append-only consumed ids: a cache miss must not re-emit /approve over /hold."""
    comments = {9: _cmts(
        (900, bw.OWNER, "/packet 54572 approve"),
        (901, bw.OWNER, "/packet 54572 hold"),
    )}
    batch_state = {"batches": {"9": {"packets": [54572]}},
                   "processed": {"54572": {"packet_comment_id": 901,
                                           "packet_comment_ids": [900, 901],
                                           "status": "hold",
                                           "decided_at": "2026-12-07T00:00:00Z",
                                           "decided_by": bw.OWNER}}}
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
    comments = {9: _cmts((910, bw.OWNER, "/packet 54572 approve"))}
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
    monkeypatch.setattr(bw, "_comments_all", lambda repo, number: _cmts((77, bw.OWNER, "/packet 54572 approve")))
    assert bw.scan_packets(st, set()) == []


def test_approval_scan_consumed_filter(monkeypatch):
    monkeypatch.setattr(
        bw, "_comments_all",
        lambda repo, number: _cmts(
            (11, bw.OWNER, "/approve 141876\nfirst body"),
            (12, bw.OWNER, "/approve 54572\nsome comment body"),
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
        (55, bw.OWNER, "Example:\n```\n/approve 141876\n/packet 54572 approve\n```\nNothing here."),
        (56, bw.OWNER, "Tilde fence:\n~~~\n/approve 141876 comment\n/packet 54572 stack\n~~~\nDone."),
        (57, bw.OWNER, "Unclosed fence:\n```markdown\n/approve 141876\n/packet 54572 hold"),
        (58, bw.OWNER, "> /approve 141876\n>> /packet 54572 approve\n  > /approve 54572 comment"),
        (
            59,
            bw.OWNER,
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
        (60, bw.OWNER, "\n".join([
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
        batch_comments={9: _cmts((99, bw.OWNER, "/packet 54572 approve"))},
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
        (9, f"✅ `/packet 54572 approve` — recorded (status: **approved**).\n\n<!-- elephant:packet:{bw.PRIVATE_REPO}:9:99:0:54572 -->")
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
        gate_comments=_cmts((201, bw.OWNER, "/approve 54572\nUpstream note")),
        batch_comments={9: _cmts((301, bw.OWNER, "/packet 54572 stack"))},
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
    assert env["posted_private"] == [(9, f"✅ `/packet 54572 stack` — recorded (status: **stack**).\n\n<!-- elephant:packet:{bw.PRIVATE_REPO}:9:301:0:54572 -->")]


def test_main_approve_403_credential_error_cleans_wal_runs_packet_and_saves_state(
    monkeypatch, tmp_path, capsys
):
    monkeypatch.setenv("LEG_B", "1")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    env = _setup_offline_main(
        monkeypatch,
        tmp_path,
        gate_comments=_cmts(
            (201, bw.OWNER, "/approve 141876\nFirst note"),
            (202, bw.OWNER, "/approve 72269\nSecond note"),
        ),
        batch_comments={9: _cmts((302, bw.OWNER, "/packet 54572 hold"))},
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
    assert env["posted_private"] == [(9, f"✅ `/packet 54572 hold` — recorded (status: **hold**).\n\n<!-- elephant:packet:{bw.PRIVATE_REPO}:9:302:0:54572 -->")]


def test_write_ahead_written_before_post_and_updated_on_success(monkeypatch, tmp_path):
    monkeypatch.setenv("LEG_B", "1")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    env = _setup_offline_main(
        monkeypatch,
        tmp_path,
        gate_comments=_cmts((401, bw.OWNER, "/approve 54572 comment\nVerified fix:\n```py\npass\n```")),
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
        gate_comments=_cmts((501, bw.OWNER, "/approve 54572\nAmbiguous timeout body")),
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

    # The ambiguous request reached GitHub. Recover its actual permalink through the
    # authenticated marker even if local consumption state was lost.
    landed = "Ambiguous timeout body\n\n" + json.loads(wal_path.read_text())["event_marker"]
    existing = bw._comments_all
    monkeypatch.setattr(bw, "_comments_all", lambda repo, number: [
        {"id": 667, "html_url": "https://github.com/example/project/issues/1#issuecomment-667",
         "created_at": "2026-01-01", "user": {"login": bw.OWNER}, "body": landed}
    ] if repo == bw.UPSTREAM else existing(repo, number))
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
            (601, bw.OWNER, "/approve 54572\nAlready posted"),
            (602, bw.OWNER, "/approve 72269\nAlready pending"),
        ),
        batch_comments={
            9: _cmts(
                (701, bw.OWNER, "/packet 54572 approve"),
                (702, bw.OWNER, "/packet 54572 stack"),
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
                (801, bw.OWNER, "/packet 54572 hold\n/packet 72269 stack"),
                (802, bw.OWNER, "/packet 54572 approve"),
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
        gate_comments=_cmts((901, bw.OWNER, "/approve 141876\nMust not be touched by --packets")),
        batch_comments={9: _cmts((902, bw.OWNER, "/packet 54572 approve"))},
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
    assert env["posted_private"] == [(9, f"✅ `/packet 54572 approve` — recorded (status: **approved**).\n\n<!-- elephant:packet:{bw.PRIVATE_REPO}:9:902:0:54572 -->")]


def test_deleted_state_json_packets_replay_emits_zero_duplicate_comments(monkeypatch, tmp_path):
    """Deleting state.json from disk and re-running --packets twice must never duplicate confirmations."""
    env = _setup_offline_main(
        monkeypatch,
        tmp_path,
        batch_comments={9: _cmts((910, bw.OWNER, "/packet 54572 approve"))},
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
    import hashlib
    monkeypatch.setattr(bw, "ROOT", tmp_path)
    logs = tmp_path / "bot" / "receipts" / "logs"
    logs.mkdir(parents=True)
    for record in expected_receipts.values():
        raw = record["signal"].encode()
        record["log_sha256"] = hashlib.sha256(raw).hexdigest()
        (logs / (record["log_sha256"] + ".log")).write_bytes(raw)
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

    import shutil
    shutil.copytree(logs, env["receipts_dir"] / "logs", dirs_exist_ok=True)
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
    assert "write" not in verify_block
    assert "https://github.com/WasmEdge/WasmEdge/releases/download/" in verify_block
    assert re.search(r'WASMEDGE_SHA256:\s*"[0-9a-f]{64}"', verify_block)
    assert "sha256sum -c" in verify_block
    assert "pytest proto conversions/54572-fuzzy-guard bot" in verify_block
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
        assert list(doc["jobs"].keys()) == ["verify", "watch", "publish"]
        assert doc["jobs"]["verify"]["permissions"] == {"contents": "read"}
        assert doc["jobs"]["publish"]["uses"] == "./.github/workflows/site.yml"
        assert doc["jobs"]["watch"]["needs"] == "verify"
        assert doc["jobs"]["watch"]["permissions"] == {"contents": "write", "issues": "write"}


def test_packet_failed_confirmation_is_retried(monkeypatch, tmp_path):
    """A confirmation that never posted MUST be retried (write-after-confirm, F4)."""
    comments = {9: _cmts((910, bw.OWNER, "/packet 54572 approve"))}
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
