"""Poll repository activity, prepare a digest and run explicitly approved commands."""
from __future__ import annotations

import argparse
import copy
import datetime
import hashlib
import html
import itertools
import json
import os
import re
import shutil
from pathlib import Path
import subprocess
import sys
import time

try:
    from . import operations, watch_poll
    from .decisions import (
        PACKET_ACTIONS,
        PACKET_ACTION_TO_STATUS,
        PacketStatus,
        is_decided,
        normalize_packet_status,
    )
except ImportError:
    import operations
    import watch_poll
    from decisions import (
        PACKET_ACTIONS,
        PACKET_ACTION_TO_STATUS,
        PacketStatus,
        is_decided,
        normalize_packet_status,
    )

UPSTREAM = "NousResearch/hermes-agent"
# The repository this bot runs for: Actions supplies it, so a fork's run addresses the fork. The default is the
# maintainer's repository, never a collaborator's.
PRIVATE_REPO = os.environ.get("GITHUB_REPOSITORY") or os.environ.get("ELEPHANT_REPOSITORY") or "c0wb0yp0tat0/the-elephant"
OWNER = PRIVATE_REPO.partition("/")[0]
TRACKED = [143379, 141876, 54572, 72269, 116673, 118, 115, 116, 139606, 121543]
SEARCHES = [
    "repo:NousResearch/hermes-agent is:open label:tool/memory",
    "repo:NousResearch/hermes-agent is:open label:area/compression",
]
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_STATE = Path.home() / ".hermes" / "state" / "backlog-watch.json"
DEFAULT_OUT = ROOT / "bot" / "outbox"
REPORTS_DIR = ROOT / "bot" / "reports"


def _run(cmd: list[str], timeout: int = 90) -> subprocess.CompletedProcess:
    last = None
    for attempt in range(3):
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            last = f"timeout after {timeout}s"
            if attempt < 2:
                time.sleep(2 * (attempt + 1))
                continue
            raise RuntimeError(f"command timed out: {' '.join(cmd)}")
        if out.returncode == 0:
            return out
        last = out
        if attempt < 2:
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"command failed: {' '.join(cmd)}: {last.stderr.strip() if last else ''}")


def gh_json(args: list[str]):
    return json.loads(_run(["gh", "api", *args]).stdout)


def search_numbers(query: str, cursor: dict | None = None) -> list[int]:
    return operations.search(_run, query, cursor)


def _comments_all(repo: str, number: int) -> list[dict]:
    """All comments for an issue, every page."""
    return operations.comments(_run, repo, number)


def snapshot_issue(number: int) -> dict:
    issue = gh_json([f"repos/{UPSTREAM}/issues/{number}"])
    comments = _comments_all(UPSTREAM, number)
    last = comments[-1] if comments else None
    return {
        "number": number,
        "title": issue["title"],
        "state": issue["state"],
        "labels": sorted(label["name"] for label in issue.get("labels", [])),
        "updated_at": issue["updated_at"],
        "comments": len(comments),
        "last_comment_id": last["id"] if last else None,
        "last_comment_user": last["user"]["login"] if last else None,
        "last_comment_at": last["created_at"] if last else None,
        "last_comment_preview": (last["body"] or "")[:240] if last else "",
    }


def snapshot(numbers: list[int]) -> dict:
    return {str(n): snapshot_issue(n) for n in numbers}


def diff(prev: dict, curr: dict) -> list[dict]:
    changes = []
    for key, snap in curr.items():
        if key not in prev:
            changes.append({"type": "new", "number": snap["number"], "title": snap["title"], "state": snap["state"]})
            continue
        old = prev[key]
        if old["state"] != snap["state"]:
            changes.append({"type": "state", "number": snap["number"], "from": old["state"], "to": snap["state"]})
        if old["labels"] != snap["labels"]:
            changes.append({"type": "labels", "number": snap["number"], "from": old["labels"], "to": snap["labels"]})
        if old["comments"] != snap["comments"] or (
            old.get("last_comment_id") is not None
            and old.get("last_comment_id") != snap.get("last_comment_id")
        ):
            changes.append({
                "type": "comments", "number": snap["number"],
                "from": old["comments"], "to": snap["comments"],
                "user": snap["last_comment_user"], "preview": snap["last_comment_preview"],
            })
        elif old["updated_at"] != snap["updated_at"]:
            changes.append({"type": "updated", "number": snap["number"], "at": snap["updated_at"]})
    for key, old in prev.items():
        if key not in curr:
            changes.append({"type": "left_scope", "number": old["number"], "title": old.get("title", "")})
    return changes


class EventBatch(list):
    def __init__(self, events=(), *, retention_gap=False, pages=0):
        super().__init__(events)
        self.retention_gap = retention_gap
        self.pages = pages


def conditional_events(etag: str | None, seen_ids=()):
    """Read the conditional event stream, including every advertised page."""
    events, ids, first_etag = [], set(), None
    for page in range(1, 11):
        cmd = ["gh", "api", "-i", f"repos/{UPSTREAM}/events?per_page=100&page={page}"]
        if etag and page == 1:
            cmd += ["-H", f"If-None-Match: {etag}"]
        raw = ""
        for attempt in range(3):
            try:
                out = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
            except subprocess.TimeoutExpired:
                if attempt < 2:
                    time.sleep(2 * (attempt + 1))
                    continue
                raise RuntimeError(f"events request timed out: {' '.join(cmd)}")
            raw = out.stdout.replace("\r\n", "\n")
            if "HTTP/" in raw.split("\n", 1)[0]:
                break
            if attempt < 2:
                time.sleep(2 * (attempt + 1))
        if not raw.startswith("HTTP/"):
            raise RuntimeError("events endpoint returned no HTTP status line")
        head, _, body = raw.partition("\n\n")
        lines = head.splitlines()
        status = int(lines[0].split()[1])
        headers = {}
        for line in lines[1:]:
            if ":" in line:
                key, value = line.split(":", 1)
                headers[key.lower()] = value.strip()
        if page == 1:
            first_etag = headers.get("etag")
        if status != 200:
            if page > 1 and status == 304:
                raise RuntimeError("unexpected 304 on an unconditional events page")
            return status, first_etag, []
        rows = json.loads(body)
        if not isinstance(rows, list) or any(not isinstance(row, dict) or not isinstance(row.get("id"), str) for row in rows):
            raise RuntimeError("events endpoint returned an invalid page")
        page_ids = [row["id"] for row in rows]
        if len(set(page_ids)) != len(page_ids) or ids.intersection(page_ids):
            raise RuntimeError("events changed while paging; retry the poll")
        ids.update(page_ids)
        events.extend(rows)
        if not re.search(r'rel="?next"?', headers.get("link", "")):
            # Raw zero-overlap signal at any stream length; main() weighs stream
            # depth and poll continuity before calling it a retention gap.
            gap = bool(seen_ids and not ids.intersection(seen_ids))
            return status, first_etag, EventBatch(events, retention_gap=gap, pages=page)
    raise RuntimeError("events pagination exceeded 10 pages")


def event_info(event: dict):
    kind = event.get("type")
    payload = event.get("payload", {})
    actor = (event.get("actor") or {}).get("login")
    if kind == "IssuesEvent":
        issue = payload.get("issue", {})
        return {"number": issue.get("number"), "event": "issue", "action": payload.get("action"),
                "title": issue.get("title", ""), "user": actor}
    if kind == "IssueCommentEvent":
        issue = payload.get("issue", {})
        comment = payload.get("comment", {})
        return {"number": issue.get("number"), "event": "comment", "action": payload.get("action"),
                "title": issue.get("title", ""), "user": (comment.get("user") or {}).get("login") or actor,
                "preview": (comment.get("body") or "")[:240]}
    if kind == "PullRequestEvent":
        pr = payload.get("pull_request", {})
        return {"number": pr.get("number"), "event": "pr", "action": payload.get("action"),
                "title": pr.get("title", ""), "user": actor}
    if kind in ("PullRequestReviewEvent", "PullRequestReviewCommentEvent"):
        pr = payload.get("pull_request", {})
        review = payload.get("review") or payload.get("comment") or {}
        return {"number": pr.get("number"), "event": "pr-review", "action": payload.get("action"),
                "title": pr.get("title", ""), "user": (review.get("user") or {}).get("login") or actor}
    return None


def verify() -> dict:
    """Run the rig's cheap instruments and return their receipts."""
    receipts = {}
    checks = [
        ("read-restore", ["sh", "RUN.sh"], Path(os.environ.get("ELEPHANT_READ_RESTORE_KIT", str(ROOT.parent / "read-restore-kit" / "plain" / "kit"))), "RECEIPT_SHA256"),
        ("wasi-case-table", [sys.executable, "xcheck.py", "--cases"], Path(os.environ.get("ELEPHANT_ENFORCEMENT_KIT", str(ROOT.parent / "enforcement-evidence" / "kit" / "wasm"))), "RESULT"),
        ("proto", [sys.executable, "-m", "pytest", "proto", "-q"], ROOT, "passed"),
    ]
    log_dir = ROOT / "bot" / "receipts"
    log_dir.mkdir(parents=True, exist_ok=True)
    for name, cmd, cwd, needle in checks:
        try:
            present = cwd.exists()
        except OSError:
            present = False
        if not present:
            receipts[name] = {"exit": None, "signal": "skipped (instrument not present on this host)"}
            continue
        try:
            out = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=300)
        except (subprocess.TimeoutExpired, OSError) as exc:
            detail = f"timed out after {exc.timeout}s" if isinstance(exc, subprocess.TimeoutExpired) else str(exc)
            (log_dir / f"{name}.log").write_text(f"{detail}\n", encoding="utf-8")
            receipts[name] = {"exit": -1, "signal": detail}
            continue
        (log_dir / f"{name}.log").write_text(out.stdout + out.stderr, encoding="utf-8")
        line = next((ln for ln in (out.stdout + out.stderr).splitlines() if needle in ln), "")
        receipts[name] = {"exit": out.returncode, "signal": line.strip()}
    return receipts


def render_markdown(digest: dict) -> str:
    lines = [
        f"# Backlog watch — {digest['generated_at']}",
        "",
        f"**{len(digest['changes'])} change(s)** across {digest['item_count']} tracked items.",
        "",
    ]
    for change in digest["changes"]:
        if change["type"] == "event_gap":
            lines.append("- **Event history may be incomplete:** the retained stream did not overlap the previous poll. Current in-scope snapshots were reconciled; older individual events may be unrecoverable.")
            continue
        number = change["number"]
        url = f"https://github.com/{UPSTREAM}/issues/{number}"
        esc = lambda v: html.escape(str(v or ""), quote=False)
        if change["type"] == "comments":
            lines.append(f"- [#{number}]({url}) comments {change['from']}→{change['to']} — **{esc(change.get('user'))}**: {esc(change.get('preview'))}")
        elif change["type"] == "state":
            lines.append(f"- [#{number}]({url}) state {change['from']} → {change['to']}")
        elif change["type"] == "labels":
            lines.append(f"- [#{number}]({url}) labels {change['from']} → {change['to']}")
        elif change["type"] == "new":
            lines.append(f"- [#{number}]({url}) new in scope: {esc(change.get('title'))}")
        elif change["type"] == "left_scope":
            lines.append(f"- [#{number}]({url}) left scope")
        elif change["type"] == "activity":
            lines.append(f"- [#{number}]({url}) {esc(change.get('event'))} {esc(change.get('action'))} — **{esc(change.get('user'))}** {esc(change.get('preview'))}")
        else:
            lines.append(f"- [#{number}]({url}) updated {change.get('at','')}")
    if digest.get("receipts"):
        lines += ["", "## Rig receipts", ""]
        for name, receipt in digest["receipts"].items():
            lines.append(f"- `{name}` exit={receipt['exit']} — {receipt['signal']}")
    card_path = ROOT / "bot" / "receipts" / "latest-card.json"
    if card_path.exists():
        card = json.loads(card_path.read_text(encoding="utf-8"))
        mech = card.get("mechanisms", {})
        mech = mech if isinstance(mech, dict) else {}
        fired, required = mech.get("fired"), mech.get("required", 40)
        measured = type(fired) is int and type(required) is int and required > 0 and 0 <= fired <= required
        composition = f"{fired}/{required} fired" if measured else "not measured"
        record = card.get("run_record")
        source = f" (`{record}`)" if record else ""
        kern = card.get("kernel", {})
        lines += [
            "",
            "## Verification card",
            "",
            f"- 40/8 composition: **{composition}**{source}",
            f"- Kernel: CEG **{'valid' if kern.get('ceg_valid') else 'INVALID'}**, decisions **{'valid' if kern.get('decisions_valid') else 'INVALID'}** ({kern.get('decision_count')} decisions / {kern.get('event_count')} events)",
            f"- Digest sha256: `{card.get('digest_sha256', '')[:16]}…`",
        ]
    lines += [
        "",
        "*Read-only upstream. No comments, labels, closes, or assignments were written to NousResearch/hermes-agent. Human review required before any upstream action.*",
        "",
        f"@{OWNER}",
    ]
    return "\n".join(lines)


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_bytes((json.dumps(data, indent=2, sort_keys=True) + "\n").encode())
    os.replace(tmp, path)


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def load_state(path: Path) -> dict:
    if not path.exists():
        return {"items": {}, "issue_number": None, "seen_event_ids": [], "etag": None}
    return json.loads(path.read_text(encoding="utf-8"))


def save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def stage_verify_bundle(receipts_file: Path, bundle: Path, receipts_dir: Path) -> None:
    """Stage the verify job's receipts and instrument logs into the upload bundle.

    The bundle is the artifact the watch job consumes; a copy failure must fail
    loudly (never silently drop the evidence); the no-log case (all instruments
    skipped) is the guard.
    """
    (bundle / "logs").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(receipts_file, bundle / "verify-receipts.json")
    for log in sorted(receipts_dir.glob("*.log")):
        if not log.is_file():
            raise RuntimeError(f"instrument log {log.name} is not a regular file; refusing to stage")
        shutil.copyfile(log, bundle / "logs" / log.name)


def stage_verify_logs(bundle: Path, receipts_dir: Path, receipts_file: Path) -> None:
    """Stage the verify bundle's receipts and instrument logs into the workspace.

    The bundle is the current run's evidence; the workspace's log set must match it
    exactly. A copy failure fails loudly (never silently destroys restored evidence);
    logs present for instruments the receipts say were skipped, and logs with no
    receipt at all, are pruned with a warning; malformed exits are warned.
    """
    receipts_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(bundle / "verify-receipts.json", receipts_file)
    bundle_logs = bundle / "logs"
    for log in sorted(bundle_logs.glob("*.log")):
        if not log.is_file():
            raise RuntimeError(f"bundle log {log.name} is not a regular file; refusing to stage")
        shutil.copyfile(log, receipts_dir / log.name)
    # Prune the workspace's logs the bundle does not carry (stale restored evidence).
    for f in sorted(receipts_dir.glob("*.log")):
        if f.is_file() and not (bundle_logs / f.name).is_file():
            f.unlink()
    receipts = json.loads(receipts_file.read_text(encoding="utf-8"))
    ws_logs = {p.name for p in receipts_dir.glob("*.log") if p.is_file()}
    for name, r in receipts.items():
        if not isinstance(r, dict):
            print(f"::warning::Receipt for {name} is not an object; cannot validate its log")
            continue
        log = f"{name}.log"
        exit_code = r.get("exit")
        if isinstance(exit_code, int) and log not in ws_logs:
            print(f"::warning::Instrument {name} ran (exit {exit_code}) but its log is missing from {receipts_dir}")
        elif exit_code is None and log in ws_logs:
            print(f"::warning::Log {log} is present for an instrument the receipts say was skipped; pruning it")
            (receipts_dir / log).unlink()
        elif not isinstance(exit_code, (int, type(None))):
            print(f"::warning::Instrument {name} has a malformed exit {exit_code!r}; cannot validate its log")
    for log in sorted(ws_logs):
        if log not in {f"{n}.log" for n in receipts}:
            print(f"::warning::Log {log} has no receipt; pruning it")
            (receipts_dir / log).unlink()


def sync_ledger_artifacts(root: Path, dst: Path, state_path: Path | None = None, *, required: bool = True) -> None:
    """Copy bot/ artifacts into the ops-state checkout, pruning the ledger's stale
    *.log files the run did not produce (copytree is additive and never prunes)."""
    src = root / "bot"
    dst.mkdir(parents=True, exist_ok=True)
    chosen = state_path if state_path is not None else src / "state.json"
    target = dst / "state.json"
    pending = operations.pending_state(root, chosen, target) if required or chosen.exists() else None
    operations.stage_batch_state(root, dst, required=required)
    if pending is not None:
        target.write_bytes(pending)

    for sub in ("receipts", "outbox", "reports", "batches"):
        sub_src = src / sub
        if sub_src.exists():
            shutil.copytree(sub_src, dst / sub, dirs_exist_ok=True)
        if sub == "receipts":
            # copytree is additive and the workspace may lack the dir entirely:
            # the ledger's log set must match the workspace's either way, so the
            # prune runs unconditionally.
            for stale in (dst / sub).glob("*.log"):
                if not (sub_src / stale.name).exists():
                    stale.unlink()


def _commit_ops_state(root: Path | None = None, *, state_path: Path | None = None,
                      approval_receipt: Path | None = None, retries: int = 3, sleep=time.sleep) -> bool:
    """Make the current bot/ artifacts durable on origin/ops-state. True only once the pushed tip equals local HEAD.

    Mirrors backlog-watch.yml's commit step (GITHUB_TOKEN via the ledger checkout's credentials). Fails closed:
    an absent checkout, a failed commit, or a push that never lands all return False.
    """
    root = ROOT if root is None else root
    ops = root / "_ops_state"
    if not (ops / ".git").exists():
        print(f"[ops-state] no ledger checkout at {ops}; cannot persist", file=sys.stderr)
        return False
    ident = ["-c", "user.name=github-actions[bot]", "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com"]

    def git(*a: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", "-C", str(ops), *ident, *a], capture_output=True, text=True, timeout=120)

    def abort_rebase_if_active() -> None:
        for marker in ("rebase-merge", "rebase-apply"):
            p = git("rev-parse", "--git-path", marker)
            if p.returncode == 0:
                marker_path = Path(p.stdout.strip())
                if not marker_path.is_absolute():
                    marker_path = ops / marker_path
                if marker_path.exists():
                    git("rebase", "--abort")
                    return

    orig_head = ""
    relative: Path | None = None
    approval_mutated = False

    def rollback_approval() -> None:
        if not approval_mutated:
            return
        try:
            abort_rebase_if_active()
            if orig_head:
                git("reset", "--hard", orig_head)
            if relative is not None:
                git("clean", "-fd", "--", str(relative))
        except (OSError, subprocess.SubprocessError):
            pass

    try:
        orig_head = git("rev-parse", "HEAD").stdout.strip()
        dst = ops / "bot"
        chosen = state_path if state_path is not None else root / "bot" / "state.json"
        if approval_receipt is not None:
            status = git("status", "--porcelain", "--untracked-files=all")
            if status.returncode != 0 or status.stdout:
                print("[ops-state] ledger checkout is not clean; cannot persist approval receipt", file=sys.stderr)
                return False
            relative = approval_receipt.relative_to(root)
            if relative.parent != Path("bot/receipts") or not relative.name.startswith("upstream-write-"):
                raise ValueError("invalid approval receipt path")
            target = ops / relative
            payload = approval_receipt.read_bytes()
            candidate = json.loads(payload)
            if candidate.get("attempt_id"):
                existing = json.loads(target.read_bytes()) if target.exists() else {}
                if candidate["status"] == "pending":
                    if existing and existing.get("status") != "denied":
                        raise RuntimeError("approval already reserved; reconcile before retrying")
                elif existing.get("attempt_id") != candidate["attempt_id"] or existing.get("status") != "pending":
                    raise RuntimeError("approval reservation changed; reconcile before retrying")
            target.parent.mkdir(parents=True, exist_ok=True)
            approval_mutated = True
            target.write_bytes(payload)
            to_add = str(relative)
        else:
            load_committed_approval_ids(root / "bot" / "receipts", strict=True)
            remote_approval_ids(root)
            sync_ledger_artifacts(root, dst, state_path=chosen, required=False)
            to_add = "bot/"
        if git("add", "--", to_add).returncode != 0:
            rollback_approval()
            print("[ops-state] git add failed", file=sys.stderr)
            return False
        if git("diff", "--cached", "--quiet").returncode != 0:
            done = git("commit", "-m", "chore(bot): backlog watch digest")
            if done.returncode != 0:
                rollback_approval()
                print(f"[ops-state] commit failed: {done.stderr.strip()}", file=sys.stderr)
                return False
        # Durable means HEAD is on the remote: push even when this run had nothing new to commit.
        for attempt in range(1, retries + 1):
            pulled = git("pull", "--rebase", "--autostash", "origin", "ops-state")
            if pulled.returncode != 0:
                abort_rebase_if_active()
            pushed = git("push", "origin", "HEAD:ops-state") if pulled.returncode == 0 else pulled
            if pushed.returncode == 0:
                head = git("rev-parse", "HEAD")
                ref = "refs/heads/ops-state"
                remote = git("ls-remote", "--exit-code", "origin", ref)
                if head.returncode == remote.returncode == 0 and remote.stdout.split() == [head.stdout.strip(), ref]:
                    if approval_receipt is not None:
                        approval_receipt.write_bytes((ops / relative).read_bytes())
                        return True
                    if (dst / "state.json").exists():
                        chosen.parent.mkdir(parents=True, exist_ok=True)
                        restored_state = (dst / "state.json").read_bytes()
                        chosen.write_bytes(restored_state)
                        (root / ".watch-state-base").write_bytes(b"1" + restored_state)
                    elif (root / ".watch-state-base").exists() and chosen.exists():
                        # Do not delete a caller-selected file or revive deleted state.
                        raise RuntimeError("ledger state disappeared; retry from a fresh restore")
                    batch = dst / "batch-state.json"
                    base = root / ".batch-state-base"
                    if batch.exists() or base.exists():
                        restored = batch.read_bytes() if batch.exists() else operations.EMPTY_BATCH
                        (root / "bot").mkdir(parents=True, exist_ok=True)
                        (root / "bot" / batch.name).write_bytes(restored)
                        base.write_bytes(restored)
                    for sub in ("receipts", "outbox", "reports", "batches"):
                        if (dst / sub).exists():
                            shutil.copytree(dst / sub, root / "bot" / sub, dirs_exist_ok=True)
                    return True
            if attempt < retries:
                sleep(attempt * 3)
        abort_rebase_if_active()
        rollback_approval()
        print(f"[ops-state] push failed after {retries} attempts: {pushed.stderr.strip()[:200]}", file=sys.stderr)
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        rollback_approval()
        print(f"[ops-state] persist/push error: {exc}", file=sys.stderr)
    return False


def create_issue(body: str) -> int:
    out = subprocess.run(
        ["gh", "api", f"repos/{PRIVATE_REPO}/issues", "-X", "POST", "--input", "-"],
        input=json.dumps({"title": "Backlog watch — human review", "body": body, "assignees": [OWNER]}),  # stdin: one argv entry is capped at 128 KiB
        capture_output=True, text=True, timeout=90,
    )
    if out.returncode != 0:
        raise RuntimeError(f"issue create failed: {out.stderr.strip()}")
    return json.loads(out.stdout)["number"]


_GITHUB_BODY_LIMIT = 60000  # the API rejects bodies over 65,536 characters, which would fail every retry


def fit_for_github(body: str, report_path: Path, reserved: int = 0) -> str:
    """`reserved` is the size of the markers appended afterwards, which must fit under the limit too."""
    limit = _GITHUB_BODY_LIMIT - reserved
    if len(body) <= limit:
        return body
    note = f"\n\n_Truncated to fit GitHub's comment limit; the full digest is in `{report_path.name}` under bot/reports._"
    return body[:limit - len(note)] + note


def digest_dedupe_sha(digest: dict, items: dict | None = None) -> str:
    """Hash of what actually changed. Timestamps and receipts (pytest elapsed time etc.) vary per run and must not defeat dedupe."""
    stable = {
        "baseline": bool(digest.get("baseline")),
        "changes": digest.get("changes", []),
        # Baselines carry no changes; item count and instrument exit codes (never their elapsed-time text) tell them apart.
        "item_count": digest.get("item_count") if digest.get("baseline") else None,
        # Distinct upstream events can render identical text (a comment replaced by an identical one); ids tell them apart.
        "item_marks": {str(c.get("number")): [(items or {}).get(str(c.get("number")), {}).get("updated_at"), (items or {}).get(str(c.get("number")), {}).get("last_comment_id")] for c in digest.get("changes", []) if items},
        "receipt_exits": {k: (v or {}).get("exit") for k, v in sorted((digest.get("receipts") or {}).items())},
    }
    return hashlib.sha256(json.dumps(stable, sort_keys=True).encode()).hexdigest()


def digest_marker(key: str) -> str:
    return f"<!-- backlog-watch:{key} -->"


_WATCH_REPO = PRIVATE_REPO
_MARKER_RE = re.compile(r"<!-- backlog-watch:([0-9a-f]{64}) -->")


_WATCHER_LOGIN = "github-actions[bot]"  # GITHUB_TOKEN's identity: the only bot that opens the watch issue


def _is_bot(item: dict) -> bool:
    """Only the watcher's own posts carry authority; a human or another bot quoting an old marker must not suppress a real transition."""
    return str((item.get("user") or {}).get("login", "")) == _WATCHER_LOGIN


def _is_watch_author(item: dict) -> bool:
    """The watch issue is authored by the watcher itself or, for cold recovery of the first one, by the owner. Never any other login."""
    login = str((item.get("user") or {}).get("login", ""))
    return login == _WATCHER_LOGIN or login == _WATCH_REPO.split("/", 1)[0]


def _newest_bot_post(issue_number: int) -> str:
    """Body of the newest watcher post, read from the real tail."""
    issue = json.loads(_run(["gh", "api", f"repos/{_WATCH_REPO}/issues/{issue_number}"]).stdout)
    total = int(issue["comments"])
    last_page = max(1, -(-total // 100))

    def fetch(page: int) -> list:
        batch = json.loads(_run(["gh", "api", f"repos/{_WATCH_REPO}/issues/{issue_number}/comments?per_page=100&page={page}"]).stdout)
        if not isinstance(batch, list):
            raise RuntimeError(f"comments API returned a non-list payload (page {page}): {str(batch)[:120]}")
        return batch

    seen = set()
    while batch := fetch(last_page + 1):  # the count can be stale: read on until an empty page
        operations.validate_comment_page(batch, last_page + 1, seen)
        last_page += 1
    seen = set()
    for page in range(last_page, 0, -1):  # unbounded on purpose: a truncated scan would fall back to an older marker
        batch = fetch(page)
        operations.validate_comment_page(batch, page, seen)
        for comment in reversed(batch):
            if _is_bot(comment) and _trailer(comment.get("body")):
                return comment["body"]
    return issue.get("body") or "" if _is_watch_author(issue) else ""  # no comment yet: the issue body is the newest post


def last_posted_key(issue_number: int) -> str | None:
    found = _trailer(_newest_bot_post(issue_number))
    return found.group(1) if found else None


def change_fingerprint(change: dict, items: dict) -> str:
    """Identity of one announced transition; only a comments change carries the newest comment id, so a close is not re-identified by an unrelated later comment."""
    item = items.get(str(change.get("number")), {})
    stable = {"change": {k: v for k, v in change.items() if k != "event_id"}, "mark": item.get("last_comment_id") if change.get("type") == "comments" else None}
    return hashlib.sha256(json.dumps(stable, sort_keys=True).encode()).hexdigest()[:12]


_CHANGES_RE = re.compile(r"<!-- backlog-watch-changes:([^ >]*) -->")


def posted_change_fingerprints(issue_number: int) -> set:
    """Snapshot changes already announced in the newest watcher post (newest only, so a genuine later flip back is still announced)."""
    found = _trailer(_newest_bot_post(issue_number))
    return set((found.group(2) or "").split(",")) - {""} if found else set()


_EVENTS_RE = re.compile(r"<!-- backlog-watch-events:([^ >]*) -->")


_TRAILER_RE = re.compile(
    r"<!-- backlog-watch:([0-9a-f]{64}) -->\s*(?:<!-- backlog-watch-changes:([^ >]*) -->\s*)?(?:<!-- backlog-watch-events:([^ >]*) -->\s*)?\Z"
)


def _trailer(body: str):
    """Metadata is trusted only as the very end of a bot post: labels and previews are upstream text and may quote a marker."""
    return _TRAILER_RE.search(body or "")


def events_marker(ids: list) -> str:
    return f"<!-- backlog-watch-events:{','.join(str(i) for i in ids)} -->"


def posted_event_ids(issue_number: int) -> set:
    """Events already announced in the newest watcher post; a lost state commit must not announce them again."""
    found = _trailer(_newest_bot_post(issue_number))
    return set((found.group(3) or "").split(",")) - {""} if found else set()


def already_posted(issue_number: int, key: str) -> bool:
    """Durable idempotency: compare with the LAST watcher post only, so a real A->B, B->A, A->B sequence still announces the final transition."""
    return last_posted_key(issue_number) == key


def find_watch_issue() -> int | None:
    """Reconcile before creating: a created issue whose state commit was lost must be reused, not duplicated.

    A bot-authored issue (with its trailer) always wins. An owner-authored one (cold recovery of the first watch issue,
    which has no trailer) is only a fallback, so it can never shadow the bot's issue, and a lookalike from any other login never matches.
    """
    owner = _WATCH_REPO.split("/", 1)[0]
    owner_match = None
    seen_pages: set[tuple[int, ...]] = set()
    for page in itertools.count(1):  # unbounded on purpose: a newly created issue sits at the end of an ascending list
        out = _run(["gh", "api", f"repos/{_WATCH_REPO}/issues?state=all&per_page=100&sort=created&direction=asc&page={page}"])
        batch = json.loads(out.stdout)
        if not isinstance(batch, list):
            raise RuntimeError(f"watch issue list page {page} expected a JSON list")
        page_numbers: list[int] = []
        for item in batch:
            if not isinstance(item, dict):
                raise RuntimeError(f"watch issue list page {page} contained non-object entry")
            number = item.get("number")
            if isinstance(number, bool) or not isinstance(number, int) or number < 0:
                raise RuntimeError(f"watch issue list page {page} contained invalid issue number: {number!r}")
            page_numbers.append(number)
        page_sig = tuple(page_numbers)
        if page_sig and page_sig in seen_pages:
            raise RuntimeError(f"watch issue list page {page} repeated an earlier page")
        seen_pages.add(page_sig)
        for item in batch:
            if item.get("title") == "Backlog watch — human review" and "pull_request" not in item:
                login = str((item.get("user") or {}).get("login", ""))
                if login == _WATCHER_LOGIN and _trailer(item.get("body")):
                    return item["number"]
                if owner_match is None and login == owner:  # the owner-opened #1 predates the trailer, so only its title identifies it
                    owner_match = item["number"]
        if len(batch) < 100:
            return owner_match
    return owner_match


def comment_issue(number: int, body: str) -> None:
    out = subprocess.run(
        ["gh", "api", f"repos/{PRIVATE_REPO}/issues/{number}/comments", "-X", "POST", "--input", "-"],
        input=json.dumps({"body": body}),
        capture_output=True, text=True, timeout=90,
    )
    if out.returncode != 0:
        raise RuntimeError(f"issue comment failed: {out.stderr.strip()}")


def write_report(digest: dict, body: str) -> Path:
    """Leg A: write the report into the repo so the human sees it on GitHub."""
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = digest["generated_at"].replace(":", "").replace("-", "")
    report_path = REPORTS_DIR / f"watch-{stamp}.md"
    write_text(report_path, body)
    write_text(REPORTS_DIR / "latest.md", body)
    return report_path


APPROVE_ACTIONS: frozenset[str] = frozenset({"comment"})
_DISABLED_ENV_VALUES: frozenset[str] = frozenset({"0", "false", "no", "off"})
_FENCE_OPEN_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})(.*)$")
_FENCE_CLOSE_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})[ \t]*$")


class UpstreamCredentialError(RuntimeError):
    """Raised when an upstream write fails due to repo-scoped or insufficient credentials."""


def _is_upstream_credential_error(err: str) -> bool:
    # An issue number or a proxy error containing "not found" is not proof of denial.
    statuses = set(re.findall(r"\bHTTP(?:/\d(?:\.\d)?)?\s+(\d{3})\b", err, re.I))
    return len(statuses) == 1 and statuses <= {"401", "403", "404"}


def _leg_b_enabled() -> tuple[bool, str]:
    """Return (enabled, reason) for Leg B (upstream writes)."""
    raw = os.environ.get("LEG_B")
    if raw is not None and raw.strip().lower() in _DISABLED_ENV_VALUES:
        return False, f"LEG_B={raw.strip()}"
    if os.environ.get("GITHUB_ACTIONS", "").strip().lower() == "true" and (raw or "").strip() != "1":
        return (
            False,
            "GitHub Actions repo-only GITHUB_TOKEN; set LEG_B=1 with an upstream-scoped token to enable",
        )
    return True, "enabled"


def _classify_lines(body: str) -> list[tuple[str, bool, bool]]:
    """Return [(line, in_fence, is_quote)] for each line of a comment body.

    Tracks fenced code blocks opened by 3+ backticks or 3+ tildes (an unclosed
    fence suppresses all remaining lines until EOF) and marks markdown
    blockquote lines (stripped line starting with '>').
    """
    classified: list[tuple[str, bool, bool]] = []
    fence_char: str | None = None
    fence_len = 0
    for line in body.splitlines():
        if fence_char is not None:
            classified.append((line, True, False))
            m_close = _FENCE_CLOSE_RE.match(line)
            if m_close and m_close.group(1)[0] == fence_char and len(m_close.group(1)) >= fence_len:
                fence_char = None
                fence_len = 0
            continue
        m_open = _FENCE_OPEN_RE.match(line)
        if m_open:
            marker, info = m_open.group(1), m_open.group(2)
            # CommonMark: backtick fence info strings cannot contain backticks.
            if marker[0] == "~" or "`" not in info:
                fence_char = marker[0]
                fence_len = len(marker)
                classified.append((line, True, False))
                continue
        is_quote = line.lstrip().startswith(">")
        classified.append((line, False, is_quote))
    return classified


def _command_lines(body: str) -> list[str]:
    """Lines of a comment body eligible for command parsing — fenced code
    blocks (``` or ~~~, including unclosed) and blockquote lines ('> ...') are
    stripped so quoted examples of /approve or /packet are never consumed."""
    return [line for line, in_fence, is_quote in _classify_lines(body) if not in_fence and not is_quote]


def _parse_approve_line(line: str) -> tuple[int, str] | None:
    """Strictly parse `/approve <positive-int> [comment]`, rejecting trailing junk."""
    parts = line.strip().split()
    if len(parts) not in (2, 3) or parts[0] != "/approve":
        return None
    if not parts[1].isascii() or not parts[1].isdigit():
        return None
    number = int(parts[1])
    if number <= 0:
        return None
    action = parts[2].lower() if len(parts) == 3 else "comment"
    if action not in APPROVE_ACTIONS:
        return None
    return number, action


def _parse_packet_line(line: str) -> tuple[int, str] | None:
    """Strictly parse `/packet <positive-int> <approve|stack|hold>`, rejecting trailing junk."""
    parts = line.strip().split()
    if len(parts) != 3 or parts[0] != "/packet":
        return None
    if not parts[1].isascii() or not parts[1].isdigit():
        return None
    number = int(parts[1])
    if number <= 0:
        return None
    action = parts[2].lower()
    if action not in PACKET_ACTIONS:
        return None
    return number, action


def _extract_approval_body(body: str) -> str:
    """Extract the upstream comment body from an /approve comment.

    Removes only top-level matched `/approve ...` command lines outside fences
    and blockquotes, preserving intentional code blocks and quotes in the
    upstream message body.
    """
    kept = [
        line
        for line, in_fence, is_quote in _classify_lines(body)
        if in_fence or is_quote or _parse_approve_line(line) is None
    ]
    return "\n".join(kept).strip()


def _approval_path(directory: Path, command: dict) -> Path:
    suffix = f"-{command['command_index']}" if command["command_count"] > 1 else ""
    return directory / f"upstream-write-{command['number']}-approval-{command['comment_id']}{suffix}.json"


def _approval_records(receipts_dir: Path, *, strict: bool):
    for path in sorted(receipts_dir.glob("upstream-write-*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("receipt is not an object")
            cid = data.get("approval_comment_id")
            if type(cid) is not int or cid <= 0:
                raise ValueError("invalid approval comment ID")
            if data.get("status") not in ("pending", "posted", "denied"):
                if strict:
                    raise ValueError("invalid approval receipt status")
                print(f"[receipts] warning: unknown status in {path.name}; treating as consumed", file=sys.stderr)
        except (OSError, ValueError) as exc:
            if strict or re.fullmatch(r"upstream-write-\d+-approval-\d+(?:-\d+)?\.json", path.name):
                raise RuntimeError(f"invalid local approval receipt: {path.name}") from exc
            print(f"[receipts] warning: ignoring malformed receipt {path.name}: {exc}", file=sys.stderr)
            continue
        yield path, data


def load_committed_approval_ids(receipts_dir: Path, *, strict: bool = False) -> set[int]:
    """Recover pending or posted single commands. A partial batch cannot veto a whole comment."""
    return {row["approval_comment_id"] for _, row in _approval_records(receipts_dir, strict=strict)
            if row.get("status") != "denied" and row.get("command_count", 1) == 1}


def remote_approval_ids(root: Path) -> set[int]:
    """Read and reconcile approval receipts from one fetched ops-state commit."""
    ops = root / "_ops_state"
    if not (ops / ".git").exists():
        raise RuntimeError(f"no ledger checkout at {ops}")

    def git(*args):
        try:
            return subprocess.run(
                ["git", "-C", str(ops), *args], capture_output=True, text=True, timeout=120, check=True
            ).stdout
        except (OSError, subprocess.SubprocessError) as exc:
            raise RuntimeError("could not read remote ops-state approval receipts") from exc

    refs = git("ls-remote", "--exit-code", "origin", "refs/heads/ops-state").split()
    if len(refs) != 2 or not re.fullmatch(r"[0-9a-f]{40}", refs[0]) or refs[1] != "refs/heads/ops-state":
        raise RuntimeError("invalid remote ops-state reference")
    revision = refs[0]
    git("fetch", "--no-tags", "--no-recurse-submodules", "origin", revision)
    paths = git("ls-tree", "-r", "-z", "--name-only", revision, "--", "bot/receipts").split("\0")
    ids = set()
    receipts = []
    for path in paths:
        if not re.fullmatch(r"bot/receipts/upstream-write-[^/]+\.json", path):
            continue
        try:
            contents = git("show", f"{revision}:{path}")
            data = json.loads(contents)
        except (json.JSONDecodeError, UnicodeError) as exc:
            raise RuntimeError(f"invalid committed approval receipt: {path}") from exc
        if not isinstance(data, dict):
            raise RuntimeError(f"invalid committed approval receipt: {path}")
        cid = data.get("approval_comment_id")
        if not isinstance(cid, int) or isinstance(cid, bool):
            raise RuntimeError(f"invalid approval comment ID in committed receipt: {path}")
        if data.get("status") not in ("pending", "posted", "denied"):
            raise RuntimeError(f"invalid approval receipt status in committed receipt: {path}")
        if data.get("status") != "denied" and data.get("command_count", 1) == 1:
            ids.add(cid)
        receipts.append((root / path, contents, data))
    for path, contents, remote in receipts:
        try:
            local = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
            if isinstance(local, dict) and local.get("approval_comment_id") != remote["approval_comment_id"]:
                raise ValueError("local and remote approval IDs differ")
            if isinstance(local, dict) and local.get("command_id") != remote.get("command_id"):
                raise ValueError("local and remote approval commands differ")
            # Never replace local evidence of a possible write with a denial.
            local_status = local.get("status") if isinstance(local, dict) else None
            preserve_local = (local_status in ("pending", "posted") and remote["status"] == "denied") or (
                local_status == "posted" and remote["status"] == "pending"
            )
            if not preserve_local:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(contents, encoding="utf-8")
        except (OSError, ValueError) as exc:
            raise RuntimeError(f"could not reconcile approval receipt: {path.name}") from exc
    return ids


def load_committed_packet_ids(batch_state_path: Path) -> set[int]:
    """Derive durable consumed /packet comment IDs from committed batch-state.json."""
    ids: set[int] = set()
    if not batch_state_path.exists():
        return ids
    try:
        st = json.loads(batch_state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"[batch-state] warning: ignoring malformed {batch_state_path.name}: {exc}", file=sys.stderr)
        return ids
    if not isinstance(st, dict):
        return ids
    processed = st.get("processed")
    if not isinstance(processed, dict):
        return ids
    for entry in processed.values():
        if not isinstance(entry, dict):
            continue
        cid = entry.get("packet_comment_id")
        if isinstance(cid, int) and not isinstance(cid, bool):
            ids.add(cid)
        cids = entry.get("packet_comment_ids")
        if isinstance(cids, list):
            for item in cids:
                if isinstance(item, int) and not isinstance(item, bool):
                    ids.add(item)
    return ids


def _approval_commands(issue_number: int, comment: dict) -> list[dict]:
    """A block of adjacent command lines addresses the text immediately following it."""
    raw = comment.get("body") or ""
    lines = _classify_lines(raw)
    starts = []
    for i, (line, fenced, quoted) in enumerate(lines):
        if not fenced and not quoted and (parsed := _parse_approve_line(line)):
            starts.append((i, *parsed))
    if not starts:
        return []
    cid = comment.get("id")
    if type(cid) is not int or cid <= 0:
        raise RuntimeError("invalid approval comment ID")
    digest = hashlib.sha256(raw.encode()).hexdigest()
    commands = []
    end, message = len(lines), ""
    for index in reversed(range(len(starts))):
        start, number, action = starts[index]
        # Preserve the historical single-command body including any preamble.
        if len(starts) == 1:
            message = _extract_approval_body(raw)
        else:
            segment = "\n".join(row[0] for row in lines[start + 1:end]).strip()
            message = segment or message
        source = f"{PRIVATE_REPO}:{issue_number}:{cid}:{index}:{UPSTREAM}:{number}:{action}"
        commands.append(dict(number=number, action=action, comment_id=cid, comment_user=OWNER,
                             command_index=index, command_count=len(starts), body=message,
                             command_id=f"{source}:{digest}"))
        end = start
    return commands[::-1]


def scan_approvals(
    issue_number: int,
    consumed: set[int] | None = None,
    receipts_dir: Path | None = None,
    consumed_commands: set[str] | None = None,
) -> list[dict]:
    """Read only owner approvals. Resolve partial progress by source, ordinal and target."""
    records = {}
    if receipts_dir is not None:
        for path, row in _approval_records(receipts_dir, strict=False):
            records.setdefault(row["approval_comment_id"], []).append((path, row))
    approvals = []
    seen = set()
    if any(not isinstance(item, str) for item in (consumed_commands or ())):
        raise RuntimeError("invalid cached approval command")
    for c in _comments_all(PRIVATE_REPO, issue_number):
        if (c.get("user") or {}).get("login") != OWNER:
            continue
        commands = _approval_commands(issue_number, c)
        if not commands:
            continue
        cid = c["id"]
        if cid in seen:
            raise RuntimeError(f"duplicate approval comment {cid}")
        seen.add(cid)
        prefix = f"{PRIVATE_REPO}:{issue_number}:{cid}:"
        cached = {key for key in (consumed_commands or ()) if key.startswith(prefix)}
        if cached - {cmd["command_id"] for cmd in commands}:
            raise RuntimeError(f"approval command changed for comment {cid}; review required")
        complete = set()
        if consumed and cid in consumed:
            if len(commands) != 1:
                raise RuntimeError(f"ambiguous legacy approval commands for comment {cid}")
            complete.add(0)
        for path, row in records.get(cid, []):
            index = row.get("command_index", 0)
            if type(index) is not int or not 0 <= index < len(commands):
                raise RuntimeError(f"invalid approval ordinal for comment {cid}")
            cmd = commands[index]
            if "command_id" in row:
                if (row["command_id"] != cmd["command_id"] or row.get("command_count") != len(commands)
                        or row.get("issue") != cmd["number"] or row.get("action") != cmd["action"]
                        or row.get("upstream") != UPSTREAM or row.get("approved_by") != OWNER
                        or _approval_path(path.parent, cmd) != path):
                    raise RuntimeError(f"approval command changed for comment {cid}; review required")
            elif (len(commands) != 1 or row.get("issue", cmd["number"]) != cmd["number"]
                  or "command_index" in row or "command_count" in row):
                raise RuntimeError(f"ambiguous legacy approval commands for comment {cid}")
            if row.get("status") != "denied":
                complete.add(index)
        for command in commands:
            if command["command_index"] in complete or command["command_id"] in cached:
                continue
            approvals.append(command)
    return sorted(approvals, key=lambda a: (a["comment_id"], a["command_index"]))


def parse_packet_comments(comments: list[dict], owner: str = OWNER) -> list[dict]:
    """Pull strict `/packet <issue> approve|stack|hold` commands from owner comments."""
    packets = []
    for c in comments:
        user = (c.get("user") or {}).get("login", "")
        if user != owner:
            continue
        for line in _command_lines(c.get("body") or ""):
            parsed = _parse_packet_line(line)
            if parsed is None:
                continue
            number, action = parsed
            packets.append({"number": number, "action": action, "comment_id": c.get("id")})
    return packets


def packet_confirmation_body(packet: dict, canonical_status: str) -> str:
    suffix = f":{packet['command_index']}" if "command_index" in packet else ""
    return (f"✅ `/packet {packet['number']} {packet['action']}` — recorded (status: **{canonical_status}**)."
            f"\n\n<!-- packet-confirmation:{packet['comment_id']}:{packet['number']}:{packet['action']}{suffix} -->")


def packet_identity(packet: dict) -> str:
    return f"{packet['batch_issue']}:{packet['comment_id']}:{packet['command_index']}:{packet['number']}"


def packet_receipt_path(batch_issue: int, comment_id: int, number: int, action: str, index: int) -> Path:
    return ROOT / "bot" / "receipts" / f"packet-confirmation-{batch_issue}-{comment_id}-{number}-{action}-{index}.json"


def packet_confirmation_exists(batch_issue: int, body: str, packet: dict | None = None) -> bool:
    comments = _comments_all(PRIVATE_REPO, batch_issue)
    if any(_is_watch_author(c) and (c.get("body") or "") == body for c in comments):
        return True
    if packet is None:
        return False
    old_packet = {k: v for k, v in packet.items() if k != "command_index"}
    old_body = packet_confirmation_body(old_packet, PACKET_ACTION_TO_STATUS[packet["action"]].value)
    if not any(_is_watch_author(c) and (c.get("body") or "") == old_body for c in comments):
        return False
    source = next((c for c in comments if c.get("id") == packet["comment_id"]), None)
    matching = [p for p in parse_packet_comments([source] if source else [])
                if p["number"] == packet["number"] and p["action"] == packet["action"]]
    if len(matching) != 1:
        raise RuntimeError(f"ambiguous legacy packet confirmation for comment {packet['comment_id']}")
    return True


def scan_packets(batch_state_path: Path, consumed: set[int] | None = None) -> list[dict]:
    """Scan recorded batch issues (batch-state.json) for /packet commands."""
    if not batch_state_path.exists():
        return []
    st = json.loads(batch_state_path.read_text(encoding="utf-8"))
    packets = []
    for issue_no in (st.get("batches") or {}):
        comments = _comments_all(PRIVATE_REPO, int(issue_no))
        for comment in comments:
            commands = parse_packet_comments([comment])
            for index, p in enumerate(commands):
                p.update(batch_issue=int(issue_no), command_index=index)
                row = (st.get("processed") or {}).get(str(p["number"]), {})
                if packet_identity(p) in row.get("packet_command_ids", []):
                    continue
                legacy = row.get("legacy_packet_comment_ids")
                if legacy is None:
                    legacy = list(row.get("packet_comment_ids", []))
                    if row.get("packet_comment_id") is not None:
                        legacy.append(row["packet_comment_id"])
                if p["comment_id"] in legacy:
                    if sum(cmd["number"] == p["number"] for cmd in commands) != 1:
                        raise RuntimeError(f"ambiguous legacy packet commands for comment {p['comment_id']}")
                    continue
                if len(commands) == 1 and p["comment_id"] in (consumed or ()):
                    continue
                packets.append(p)
    return sorted(packets, key=lambda p: (p["comment_id"], p["command_index"], p["batch_issue"]))


def _execute_approvals(state: dict, durable: bool) -> bool:
    directory = ROOT / "bot" / "receipts"
    consumed = set(state.get("consumed_approval_ids", []))
    done = set(state.get("consumed_approval_commands", []))
    try:
        consumed |= load_committed_approval_ids(directory, strict=durable)
        if durable:
            consumed |= remote_approval_ids(ROOT)
        if state.get("issue_number") is None:
            return True
        commands = scan_approvals(state["issue_number"], consumed, directory, done)
    except RuntimeError as exc:
        print(f"[approve] {exc}; not posting", file=sys.stderr)
        return False
    enabled, reason = _leg_b_enabled()
    if commands and enabled and not durable:
        print("[approve] warning: local receipts only; check the ledger before switching publishers", file=sys.stderr)
    for cmd in commands:
        number = cmd["number"]
        if not enabled:
            print(f"[approve #{number}] upstream write not permitted ({reason}); command stays pending for the rig")
            continue
        if not cmd["body"]:
            print(f"[approve #{number}] no body after /approve; skipping")
            continue
        path = _approval_path(directory, cmd)
        key = hashlib.sha256(cmd["command_id"].encode()).hexdigest()
        body = f"{cmd['body']}\n\n<!-- elephant-approval:{key} -->"
        # Different publishers must produce conflicting reservations, even in the same second.
        record = dict(status="pending", upstream=UPSTREAM, issue=number, action=cmd["action"],
                      approved_by=cmd["comment_user"], approval_comment_id=cmd["comment_id"],
                      command_index=cmd["command_index"], command_count=cmd["command_count"],
                      command_id=cmd["command_id"], attempt_id=os.urandom(16).hex(),
                      started_at=datetime.datetime.now(datetime.timezone.utc).isoformat())
        write_json(path, record)
        if durable and (not _commit_ops_state(approval_receipt=path) or json.loads(path.read_bytes()) != record):
            print(f"[approve #{number}] pending receipt not confirmed durable; not posting", file=sys.stderr)
            return False
        try:
            receipt = post_upstream_comment(number, body)
        except UpstreamCredentialError as exc:
            if durable:
                write_json(path, dict(record, status="denied"))
                if not _commit_ops_state(approval_receipt=path):
                    print(f"[approve #{number}] denial receipt not confirmed durable", file=sys.stderr)
                    return False
            else:
                path.unlink(missing_ok=True)
            print(f"[approve #{number}] upstream write not permitted ({str(exc).splitlines()[0]}); "
                  "remaining /approve commands stay pending for the rig")
            break
        write_json(path, dict(record, status="posted", comment_id=receipt["id"],
                              url=receipt["url"], created_at=receipt["created_at"]))
        if durable and not _commit_ops_state(approval_receipt=path):
            print(f"[approve #{number}] posted receipt not confirmed durable; pending record requires review", file=sys.stderr)
            return False
        print(f"[approve #{number}] confirmed {receipt['url']}")
        if cmd["command_count"] == 1:
            consumed.add(cmd["comment_id"])
        done.add(cmd["command_id"])
    state["consumed_approval_ids"] = sorted(consumed)
    if done:
        state["consumed_approval_commands"] = sorted(done)
    return True


def post_upstream_comment(number: int, body: str) -> dict:
    """Leg B: reconcile a marked delivery before attempting an approved write."""
    marker = re.search(r"<!-- elephant-approval:[a-f0-9]{64} -->\Z", body)
    if marker:
        author = gh_json(["user"]).get("login")
        if not author:
            raise RuntimeError("missing upstream publisher identity")
        matches = [c for c in _comments_all(UPSTREAM, number)
                   if (c.get("user") or {}).get("login") == author
                   and marker.group() in (c.get("body") or "")]
        if matches:
            if len(matches) != 1 or matches[0]["body"] != body:
                raise RuntimeError("ambiguous existing approval; review before retrying")
            prior = matches[0]
            return {"id": prior["id"], "url": prior["html_url"], "created_at": prior["created_at"]}
    out = subprocess.run(
        ["gh", "api", f"repos/{UPSTREAM}/issues/{number}/comments", "-X", "POST", "--input", "-"],
        input=json.dumps({"body": body}),
        capture_output=True, text=True, timeout=90,
    )
    if out.returncode != 0:
        err = (out.stderr or out.stdout or "").strip()
        msg = (
            f"upstream comment failed (rc={out.returncode}): {err[:300]}\n"
            "Leg B needs upstream-scoped credentials (fine-grained PAT with issues:write on "
            "NousResearch/hermes-agent). The CI GITHUB_TOKEN is scoped to this repo only - "
            "run --approve from the rig, where the upstream-scoped credential lives."
        )
        if _is_upstream_credential_error(err):
            raise UpstreamCredentialError(msg)
        raise RuntimeError(msg)
    comment = json.loads(out.stdout)
    if marker and (comment.get("body") != body or (comment.get("user") or {}).get("login") != author):
        raise RuntimeError("approval response does not match the authorized publication")
    return {"id": comment["id"], "url": comment["html_url"], "created_at": comment["created_at"]}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", type=Path, default=DEFAULT_STATE)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--baseline", action="store_true")
    ap.add_argument("--runs", type=Path, help="optional local Actions run history for gap-triggered refresh")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument(
        "--verify-only",
        action="store_true",
        help="run read-only verification instruments, write receipts JSON to --receipts-file, and exit 0",
    )
    ap.add_argument(
        "--receipts-file",
        type=Path,
        help="path to write receipts JSON (--verify-only) or load precomputed receipts JSON (without running --verify)",
    )
    ap.add_argument("--record", action="store_true")
    ap.add_argument(
        "--durable-ops-state",
        action="store_true",
        help="persist baseline events, truncated reports and approval write-ahead receipts to ops-state",
    )
    ap.add_argument("--no-issue", action="store_true")
    ap.add_argument("--dispatch-bench", action="store_true")
    ap.add_argument("--replay-events", type=Path, help="read events from a JSON file without posting or saving poll state")
    ap.add_argument(
        "--packets",
        action="store_true",
        help="scan recorded batch issues for repo-local /packet commands (no upstream write path)",
    )
    ap.add_argument(
        "--approve",
        action="store_true",
        help="scan the human-gate issue for /approve commands and execute them (plus /packet)",
    )
    args = ap.parse_args(argv)

    if args.verify_only:
        receipts = verify()
        if args.receipts_file is not None:
            write_json(args.receipts_file, receipts)
        else:
            print(json.dumps(receipts, indent=2, sort_keys=True))
        return 0

    if args.replay_events:
        if args.approve or args.packets or args.dispatch_bench:
            ap.error("--replay-events cannot run live commands")
        args.no_issue = True  # A replay marker on a live post could suppress the next real event.
    elif args.durable_ops_state:
        try:
            operations.capture_cli_batch_base(ROOT)
            operations.capture_cli_state_base(ROOT, args.state)
        except (OSError, RuntimeError) as exc:
            print(f"[ops-state] cannot establish restore point: {exc}", file=sys.stderr)
            return 4

    since = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=14)).date().isoformat()
    state = load_state(args.state)
    previous_items = state.get("items", {})
    state_before = copy.deepcopy(state)
    deferred_seen: list = []
    truncated = False
    baseline = args.baseline or not previous_items
    baseline_at = state.get("baseline_at")
    if baseline or not baseline_at:
        baseline_at = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
        state["baseline_at"] = baseline_at
    watch_numbers = set(state.get("watch_numbers", [])) | set(TRACKED)
    if baseline:
        queries = [f"{q} updated:>={since}" for q in SEARCHES]
    else:
        queries = [f"{q} created:>={baseline_at}" for q in SEARCHES]
    search_nums = set()
    old_cursors = state.get("search_cursors", {})
    cursors = {q: old_cursors.get(q, {}) for q in queries}
    try:
        for query in queries:
            search_nums.update(search_numbers(query, cursors[query]))
    except (RuntimeError, ValueError, OSError):
        if args.replay_events:
            raise
        # Keep only the resumable cursors; every other field stays as it was on disk.
        partial = copy.deepcopy(state_before)
        partial["search_cursors"] = {q: c for q, c in cursors.items() if c and not c.get("complete", True)}
        save_state(args.state, partial)
        if args.durable_ops_state and not _commit_ops_state(state_path=args.state):
            save_state(args.state, state_before)
            print("[ops-state] search cursor could not be persisted; next run restarts the search", file=sys.stderr)
        raise
    state.pop("search_cursors", None)  # finished cursors would rewrite state.json every poll
    scope = watch_numbers | search_nums
    changes: list[dict] = []

    if args.dispatch_bench:
        subprocess.run(["gh", "workflow", "run", "full-seat-battery.yml", "--repo", "c0wb0yp0tat0/hermes-agent", "--ref", "main"], check=True, timeout=90)

    if args.replay_events:
        events = json.loads(args.replay_events.read_text(encoding="utf-8"))
        status, etag = 200, None
    else:
        prior_events = () if baseline else state.get("seen_event_ids", [])
        status, etag, events = conditional_events(state.get("etag"), prior_events)
    if status not in (200, 304):
        print(f"[events API status {status}] aborting; state not saved", file=sys.stderr)
        return 3
    seen = set(state.get("seen_event_ids", []))
    retention_gap = getattr(events, "retention_gap", False)
    poll_time = datetime.datetime.now(datetime.timezone.utc)
    today = poll_time.date()
    prior_poll_day = state.get("last_event_poll_day")
    try:
        days_since_poll = (today - datetime.date.fromisoformat(prior_poll_day)).days
    except (TypeError, ValueError):
        days_since_poll = None
    if retention_gap and getattr(events, "pages", 10) < 3:
        # A short stream with zero overlap is expected when a continuously-polled
        # repo is simply quiet (seen ids age out of the 90-day retention window).
        # Only a polling outage makes a short-stream gap plausible; a busy-repo
        # stream overflow still reports via the >=3-page path above. The day-grain
        # threshold can flag a 6-day-plus-minutes outage "early" — accepted: the
        # report says "possible" and a real outage of that length is already notable.
        retention_gap = days_since_poll is None or days_since_poll >= 7
    if not args.replay_events and days_since_poll is not None and days_since_poll >= 89:
        # A retention-length outage invalidates both signals: a 304 cannot disprove
        # events that arrived and expired unobserved, and on a 200 even an
        # overlapping (or initially empty) stream can hide expired intervening
        # events. Flag once, then advance continuity below.
        # A missing/corrupt token is deliberately NOT flagged here: continuity
        # tracking begins when the token first appears, and pre-token history is
        # unverifiable by design (flagging it would fire on every legacy state at
        # upgrade time and force a full scope re-snapshot on a quiet repo).
        if status in (200, 304):
            retention_gap = True
    scope.update(int(key) for key in previous_items)
    reconcile = False
    if not args.replay_events:
        state["last_event_poll_day"] = today.isoformat()
        reconcile = retention_gap or watch_poll.snapshot_due(state.get("last_snapshot_at"), poll_time, args.runs)
    current_items = dict(previous_items)
    announced: set = set()

    if baseline:
        current_items = snapshot(sorted(scope))
        if args.durable_ops_state:
            deferred_seen = [event["id"] for event in events]
        else:
            for event in events:
                seen.add(event["id"])
    else:
        touched = {}
        for event in events:
            if event["id"] in seen:
                continue
            seen.add(event["id"])
            info = event_info(event)
            if info and info.get("number") in scope:
                # Keep EVERY unseen event per issue (identity keeps look-alikes distinct in the dedupe key).
                touched.setdefault(info["number"], []).append({**info, "event_id": event.get("id")})
        if retention_gap:
            marker = hashlib.sha256("\n".join(sorted(state.get("seen_event_ids", []))).encode()).hexdigest()[:12]
            # Identity includes the outage's last-poll day: two distinct outages with an
            # unchanged seen set must each announce (same marker alone would dedupe).
            changes.append({"type": "event_gap", "number": 0, "prior_seen": marker,
                            "since_poll": prior_poll_day})
        if state.get("issue_number") is None and not args.no_issue:
            state["issue_number"] = find_watch_issue()  # reconcile first: a created issue whose state commit was lost still holds the announced events
        changes.extend(watch_poll.refresh(current_items, scope, touched, snapshot_issue, diff, reconcile))

    # Retain all differences from the last committed snapshot through repeated retries.
    fingerprints = sorted(change_fingerprint(c, current_items) for c in changes if c["type"] != "activity")
    if changes and state.get("issue_number") is not None and not args.no_issue:
        announced = posted_event_ids(state["issue_number"])
        already = posted_change_fingerprints(state["issue_number"])
        changes = [c for c in changes if (str(c["event_id"]) not in announced if c["type"] == "activity"
                                          else change_fingerprint(c, current_items) not in already)]

    if not args.replay_events and (baseline or reconcile):
        # Persisted only with the completed snapshot. A failed read, failed
        # publication or lost commit leaves the old checkpoint due for retry.
        state["last_snapshot_at"] = poll_time.isoformat()
        print(f"[reconcile] refreshed {len(scope)} watched items (events HTTP {status})")

    if (baseline or changes) and args.verify:
        receipts = verify()
    elif (baseline or changes) and args.receipts_file is not None:
        receipts = json.loads(args.receipts_file.read_text(encoding="utf-8"))
    else:
        receipts = {}
    digest = {
        "generated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "item_count": len(current_items),
        "tracked_count": len(TRACKED),
        "search_count": len(search_nums),
        "event_status": status,
        "changes": changes,
        "receipts": receipts,
        "baseline": baseline,
    }
    digest_sha = hashlib.sha256(json.dumps(digest, sort_keys=True).encode()).hexdigest()
    digest["sha256"] = digest_sha

    if baseline or changes:
        archive_dir = args.out
        if args.record and not archive_dir.resolve().is_relative_to(ROOT):
            archive_dir = ROOT / "bot/outbox"
            if not archive_dir.resolve().is_relative_to(ROOT):
                raise RuntimeError("watch archive redirects outside the repository")
        write_json(args.out / "latest.json", digest)
        if args.record:
            # The card hashes exact bytes, including the trailing newline. Never bind it to a rolling file.
            raw = (json.dumps(digest, indent=2, sort_keys=True) + "\n").encode()
            archive_dir.mkdir(parents=True, exist_ok=True)
            frozen = archive_dir / f"digest-{hashlib.sha256(raw).hexdigest()}.json"
            try:
                with frozen.open("xb") as stream:
                    stream.write(raw)
            except FileExistsError:
                if frozen.is_symlink() or frozen.read_bytes() != raw:
                    raise RuntimeError("archived digest input differs")
            record = subprocess.run(
                [sys.executable, str(ROOT / "bot" / "record_digest.py"), str(frozen), str(ROOT / "bot" / "receipts")],
                capture_output=True, text=True, timeout=300,
            )
            if record.returncode == 1:
                # Card-level invalidity (failed instrument or invalid kernel export):
                # the written card records it; warn and still post (warn-not-block).
                print(f"warning: record_digest reported an invalid card; posting digest anyway: "
                      f"{(record.stdout or record.stderr).strip()[:200]}", file=sys.stderr)
            elif record.returncode != 0:
                raise RuntimeError(f"record_digest failed operationally: {record.stderr.strip()[:400]}")
        body = render_markdown(digest)
        write_text(args.out / "latest.md", body)
        report_path = write_report(digest, body)  # Leg A: report lands in the repo
        if not args.no_issue:
            key = digest_dedupe_sha(digest, current_items)
            fresh_ids = {str(c["event_id"]) for c in changes if c.get("event_id") is not None}
            event_ids = sorted(announced | fresh_ids, key=lambda i: (len(i), i))[-1000:]  # full ten-page window
            meta = f"\n\n{digest_marker(key)}\n" + (f"<!-- backlog-watch-changes:{','.join(fingerprints)} -->\n" if fingerprints else "") + (f"{events_marker(event_ids)}\n" if event_ids else "")
            marked = fit_for_github(body, report_path, len(meta)) + meta
            truncated = len(body) + len(meta) > _GITHUB_BODY_LIMIT
            if truncated and args.durable_ops_state and (
                not _commit_ops_state(state_path=args.state) or load_state(args.state) != state_before
            ):
                # The post would name a report that exists only on this runner; publish nothing and retry whole.
                print("[ops-state] report not durable or state advanced; not posting a truncated digest", file=sys.stderr)
                return 4
            if state.get("issue_number") is None:
                state["issue_number"] = find_watch_issue()
                if state["issue_number"] is None:
                    state["issue_number"] = create_issue(marked)
                    state["last_posted_digest_sha"] = key
            # A reused issue still goes through the compare below: its newest marker may be an older digest.
            # The posted marker is authoritative; state may be a failed commit behind and must not veto a post.
            if already_posted(state["issue_number"], key):
                state["last_posted_digest_sha"] = key
                print("[issue] digest already posted; skipping duplicate comment")
            else:
                comment_issue(state["issue_number"], marked)
                state["last_posted_digest_sha"] = key
        print(body)
        print(f"\n[report written to {report_path}]")

    if args.replay_events:
        return 0  # Keep diagnostic output, never checkpoint a replay.

    # Serialise local writers as well as reserving each command on the ledger.
    approval_failed = False
    if args.approve:
        lock = ROOT / "bot" / ".approval-in-progress"
        try:
            lock.parent.mkdir(parents=True, exist_ok=True)
            lock.open("x").close()
        except FileExistsError:
            print("[approve] concurrent or interrupted publisher; review before retrying", file=sys.stderr)
            approval_failed = True
        else:
            try:
                approval_failed = not _execute_approvals(state, args.durable_ops_state)
            finally:
                lock.unlink(missing_ok=True)

    # /packet leg: repo-local batch gate (ZERO upstream write code path when
    # invoked via --packets; also runs under --approve for owner rig runs).
    # Decisions land in batch-state.json with canonical status (approved/stack/hold)
    # and durable comment IDs.
    if args.approve or args.packets:
        now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        batch_state_path = ROOT / "bot" / "batch-state.json"
        consumed_packets = (
            set(state.get("consumed_packet_ids", []))
            | load_committed_packet_ids(batch_state_path)
        )
        for p in scan_packets(batch_state_path, consumed_packets):
            bst = json.loads(batch_state_path.read_text(encoding="utf-8")) if batch_state_path.exists() else {}
            key = str(p["number"])
            proc = bst.setdefault("processed", {}).setdefault(key, {})
            canonical_status = PACKET_ACTION_TO_STATUS[p["action"]].value
            prev_ids: set[int] = set()
            existing_cid = proc.get("packet_comment_id")
            if isinstance(existing_cid, int) and not isinstance(existing_cid, bool):
                prev_ids.add(existing_cid)
            existing_cids = proc.get("packet_comment_ids")
            if isinstance(existing_cids, list):
                prev_ids.update(
                    item for item in existing_cids if isinstance(item, int) and not isinstance(item, bool)
                )
            body = packet_confirmation_body(p, canonical_status)
            receipt = packet_receipt_path(p["batch_issue"], p["comment_id"], p["number"], p["action"],
                                          p["command_index"])
            receipt_data = {"batch_issue": p["batch_issue"], "packet_comment_id": p["comment_id"],
                            "command_id": packet_identity(p),
                            "body_sha256": hashlib.sha256(body.encode()).hexdigest()}
            if not packet_confirmation_exists(p["batch_issue"], body, p):
                write_json(receipt, dict(receipt_data, status="pending"))
                comment_issue(p["batch_issue"], body)
            write_json(receipt, dict(receipt_data, status="posted"))
            proc.setdefault("legacy_packet_comment_ids", sorted(prev_ids) if "packet_command_ids" not in proc else [])
            proc["packet_command_ids"] = sorted(set(proc.get("packet_command_ids", [])) | {packet_identity(p)})
            previous = (proc.get("packet_comment_id", -1), proc.get("packet_command_index", -1))
            if (p["comment_id"], p["command_index"]) >= previous:
                proc.update(status=canonical_status, decided_at=now, decided_by=OWNER,
                            packet_comment_id=p["comment_id"], packet_command_index=p["command_index"])
            prev_ids.add(p["comment_id"])
            proc["packet_comment_ids"] = sorted(prev_ids)
            write_json(batch_state_path, bst)
            print(f"[packet #{p['number']}] {p['action']} ({canonical_status}) recorded (comment {p['comment_id']})")
            consumed_packets.add(p["comment_id"])
        state["consumed_packet_ids"] = sorted(consumed_packets)

    state["items"] = current_items
    state["watch_numbers"] = sorted(scope)
    state["baseline_at"] = baseline_at
    state["etag"] = etag or state.get("etag")
    state["seen_event_ids"] = sorted(seen, key=lambda i: (len(i), i))[-1000:]
    state["search_numbers"] = sorted(search_nums)
    if baseline or changes or not state.get("last_digest"):
        state["last_digest"] = digest_sha  # a no-change poll must not rewrite it (the timestamped hash churns state.json and redeploys the site)
    if approval_failed:
        save_state(args.state, state)
        return 4
    if args.durable_ops_state and (deferred_seen or truncated):
        candidate = dict(state)
        candidate["seen_event_ids"] = sorted(seen | set(deferred_seen), key=lambda i: (len(i), i))[-1000:]
        save_state(args.state, candidate)
        if not _commit_ops_state(state_path=args.state):
            save_state(args.state, state_before)  # revert whole: a kept snapshot/etag would make the retry a 304 and lose the events
            print("[ops-state] commit failed; state reverted so the next poll retries, exiting non-zero", file=sys.stderr)
            return 4
        return 0
    save_state(args.state, state)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
