"""Owner approvals, per-command recovery and exactly matched GitHub evidence. Offline only."""
import json
from pathlib import Path
import shutil
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import backlog_watch as bw
from test_bot_gate import _bare, _cmts, _git, _ops_fixture, _setup_offline_main


def _monitor(monkeypatch, tmp_path, comments):
    monkeypatch.setenv("LEG_B", "1")
    env = _setup_offline_main(monkeypatch, tmp_path, gate_comments=comments)
    args = ["--approve", "--no-issue", "--state", str(env["state_path"])]
    return env, args


def _result(n):
    return {"id": n, "url": "offline", "created_at": "fixture"}


def test_owner_order_repeated_target_quotes_and_fences(monkeypatch, tmp_path):
    comments = _cmts((42, bw.OWNER, "/approve 9\n/approve 10\nshared\n/approve 9\nother"),
                     (41, bw.OWNER, "/approve 8\nfirst\n> /approve 7\n~~~\n/approve 6\n~~~"),
                     (40, "someone-else", "/approve 11\nnot mine"))
    env, args = _monitor(monkeypatch, tmp_path, comments)
    posts = []
    monkeypatch.setattr(bw, "post_upstream_comment", lambda n, body: posts.append((n, body)) or _result(len(posts)))
    assert bw.main(args) == 0
    assert [(n, body.split("\n\n<!--")[0]) for n, body in posts] == [
        (8, "first\n> /approve 7\n~~~\n/approve 6\n~~~"), (9, "shared"), (10, "shared"), (9, "other")]
    assert len({body.splitlines()[-1] for _, body in posts}) == 4
    rows = [json.loads(p.read_bytes()) for p in env["receipts_dir"].glob("upstream-write-*.json")]
    assert sorted((r["issue"], r["command_index"]) for r in rows) == [(8, 0), (9, 0), (9, 2), (10, 1)]
    assert bw.main(args) == 0 and len(posts) == 4


def test_pending_command_is_not_replayed_or_conflated_with_siblings(monkeypatch, tmp_path):
    env, args = _monitor(monkeypatch, tmp_path, _cmts((41, bw.OWNER, "/approve 8\nx\n/approve 8\nx\n/approve 9\nz")))
    posts = []

    def post(n, body):
        posts.append((n, body))
        if len(posts) == 2:
            raise RuntimeError("lost reply")
        return _result(len(posts))

    monkeypatch.setattr(bw, "post_upstream_comment", post)
    with pytest.raises(RuntimeError, match="lost reply"):
        bw.main(args)
    assert bw.main(args) == 0
    assert [x[0] for x in posts] == [8, 8, 9]
    assert posts[0][1] != posts[1][1]
    assert sorted(json.loads(p.read_bytes())["status"] for p in env["receipts_dir"].glob("*.json")) == [
        "pending", "posted", "posted"]


def test_durable_reloads_partial_multi_receipts_from_fresh_checkout(monkeypatch, tmp_path):
    origin, root = _ops_fixture(tmp_path)
    commands = _cmts((101, bw.OWNER, "/approve 7\nfirst\n/approve 7\nsecond"))
    monkeypatch.setattr(bw, "_comments_all", lambda *_: commands)
    monkeypatch.setattr(bw, "_leg_b_enabled", lambda: (True, "offline"))
    delivered = []

    def post(n, body):
        if len(delivered) == 1:
            raise bw.UpstreamCredentialError("denied")
        delivered.append(body)
        return _result(1)

    monkeypatch.setattr(bw, "ROOT", root)
    monkeypatch.setattr(bw, "post_upstream_comment", post)
    assert bw._execute_approvals({"issue_number": 1}, True)
    path = "bot/receipts/upstream-write-7-approval-101-"
    assert [json.loads(_bare(origin, "show", f"ops-state:{path}{i}.json"))["status"] for i in range(2)] == [
        "posted", "denied"]
    fresh = tmp_path / "cold"
    fresh.mkdir()
    _git(fresh, "clone", "-q", str(origin), "_ops_state")
    monkeypatch.setattr(bw, "ROOT", fresh)
    monkeypatch.setattr(bw, "post_upstream_comment", lambda n, body: delivered.append(body) or _result(2))
    assert bw._execute_approvals({"issue_number": 1}, True)
    assert [body.splitlines()[0] for body in delivered] == ["first", "second"]
    assert json.loads(_bare(origin, "show", f"ops-state:{path}1.json"))["status"] == "posted"


def test_ledger_loss_uses_exact_target_author_and_marker(monkeypatch, tmp_path):
    comments = _cmts((41, bw.OWNER, "/approve 8\nx\n/approve 8\nx"))
    env, args = _monitor(monkeypatch, tmp_path, comments)
    seed = env["state_path"].read_bytes()
    upstream = []

    def post(cmd, **kwargs):
        assert cmd[2] == f"repos/{bw.UPSTREAM}/issues/8/comments"
        body = json.loads(kwargs["input"])["body"]
        row = dict(_cmts((14 + len(upstream), "publisher", body))[0], html_url="offline", created_at="fixture")
        upstream.append(row)
        return SimpleNamespace(returncode=0, stdout=json.dumps(row))

    def read(repo, number):
        if repo == bw.PRIVATE_REPO:
            return comments
        assert (repo, number) == (bw.UPSTREAM, 8)
        return upstream

    monkeypatch.setattr(bw, "gh_json", lambda args: {"login": "publisher"})
    monkeypatch.setattr(bw, "_comments_all", read)
    monkeypatch.setattr(bw.subprocess, "run", post)
    assert bw.main(args) == 0 and len(upstream) == 2
    upstream.append(dict(upstream[0], user={"login": "stranger"}, id=101))
    shutil.rmtree(env["receipts_dir"])
    env["state_path"].write_bytes(seed)
    assert bw.main(args) == 0 and len(upstream) == 3
    assert sorted(json.loads(p.read_bytes())["comment_id"] for p in env["receipts_dir"].glob("*.json")) == [14, 15]


@pytest.mark.parametrize("changed", [True, False])
def test_ambiguous_confirmations_stop_before_publication(monkeypatch, changed):
    body = "body\n\n<!-- elephant-approval:" + "f"*64 + " -->"
    rows = _cmts((14, "publisher", "modified " + body)) if changed else _cmts(
        (14, "publisher", body), (15, "publisher", body))
    monkeypatch.setattr(bw, "gh_json", lambda args: {"login": "publisher"})
    monkeypatch.setattr(bw, "_comments_all", lambda *_: rows)
    monkeypatch.setattr(bw.subprocess, "run", lambda *a, **kw: pytest.fail("duplicate write"))
    with pytest.raises(RuntimeError, match="ambiguous"):
        bw.post_upstream_comment(8, body)


def test_legacy_single_preserved_multi_requires_review(monkeypatch, tmp_path):
    commands = _cmts((24, bw.OWNER, "/approve 4\nx"))
    monkeypatch.setattr(bw, "_comments_all", lambda *_: commands)
    path = tmp_path / "upstream-write-4-approval-24.json"
    bw.write_json(path, {"approval_comment_id": 24, "status": "posted"})
    assert bw.scan_approvals(1, receipts_dir=tmp_path) == []
    commands[0]["body"] += "\n/approve 5\ny"
    with pytest.raises(RuntimeError, match="ambiguous legacy"):
        bw.scan_approvals(1, receipts_dir=tmp_path)


def test_edited_command_is_not_a_new_authorization(monkeypatch, tmp_path):
    commands = _cmts((24, bw.OWNER, "/approve 4\nx\n/approve 5\ny"))
    env, args = _monitor(monkeypatch, tmp_path, commands)
    monkeypatch.setattr(bw, "post_upstream_comment", lambda n, body: _result(n))
    assert bw.main(args) == 0
    commands[0]["body"] = "/approve 4\nx\n/approve 6\ny"
    monkeypatch.setattr(bw, "post_upstream_comment", lambda *a: pytest.fail("edited authorization"))
    assert bw.main(args) == 4


def test_concurrent_local_writer_does_not_post(monkeypatch, tmp_path):
    env, args = _monitor(monkeypatch, tmp_path, _cmts((41, bw.OWNER, "/approve 8\nx")))
    path = env["root"] / "bot/.approval-in-progress"
    path.touch()
    monkeypatch.setattr(bw, "post_upstream_comment", lambda *a: pytest.fail("parallel write"))
    assert bw.main(args) == 4
    assert path.exists()


def test_conflicting_remote_reservation_stops_stale_writer(monkeypatch, tmp_path):
    origin, root = _ops_fixture(tmp_path)
    peer = tmp_path / "peer"
    _git(root, "clone", "-q", str(origin), str(peer))
    monkeypatch.setattr(bw, "ROOT", root)
    monkeypatch.setattr(bw, "_comments_all", lambda *_: _cmts((41, bw.OWNER, "/approve 8\nx")))
    monkeypatch.setattr(bw, "_leg_b_enabled", lambda: (True, "offline"))
    monkeypatch.setattr(bw, "post_upstream_comment", lambda *a: pytest.fail("concurrent write"))
    original = bw._commit_ops_state

    def competing_claim(*, approval_receipt):
        relative = approval_receipt.relative_to(root)
        data = json.loads(approval_receipt.read_bytes())
        bw.write_json(peer / relative, dict(data, attempt_id="competing"))
        _git(peer, "add", str(relative))
        _git(peer, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "compete")
        _git(peer, "push", "-q", "origin", "ops-state")
        return original(approval_receipt=approval_receipt, retries=1)

    monkeypatch.setattr(bw, "_commit_ops_state", competing_claim)
    assert not bw._execute_approvals({"issue_number": 1}, True)
    pending = json.loads(_bare(origin, "show", "ops-state:bot/receipts/upstream-write-8-approval-41.json"))
    assert pending["attempt_id"] == "competing" and pending["status"] == "pending"


def test_state_alone_blocks_mutated_targets_and_ambiguous_errors(monkeypatch, tmp_path):
    comments = _cmts((41, bw.OWNER, "/approve 8\nx\n/approve 8\ny"))
    env, args = _monitor(monkeypatch, tmp_path, comments)
    monkeypatch.setattr(bw, "post_upstream_comment", lambda n, body: _result(n))
    assert bw.main(args) == 0
    shutil.rmtree(env["receipts_dir"])
    comments[0]["body"] = "/approve 8\nx\n/approve 9\ny"
    monkeypatch.setattr(bw, "post_upstream_comment", lambda *a: pytest.fail("mutated target"))
    assert bw.main(args) == 4
    assert not bw._is_upstream_credential_error("HTTP 502: proxy not found for issue 403")
    assert not bw._is_upstream_credential_error("HTTP 403 followed by HTTP 500")
