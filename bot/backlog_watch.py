"""Track upstream backlog changes and publish review digests to the fork.

The scheduled command processes repo-local packets. An owner-approved upstream
comment requires the separate manual posting path.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import time

try:
    from .decisions import (
        PACKET_ACTIONS,
        PACKET_ACTION_TO_STATUS,
        PacketStatus,
        is_decided,
        normalize_packet_status,
    )
except ImportError:
    from decisions import (
        PACKET_ACTIONS,
        PACKET_ACTION_TO_STATUS,
        PacketStatus,
        is_decided,
        normalize_packet_status,
    )

try:
    from . import operations
except ImportError:
    import operations

UPSTREAM = "NousResearch/hermes-agent"
PRIVATE_REPO = operations.LOCAL_REPO
OWNER = operations.OWNER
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


def search_numbers(query: str, cursor=None) -> list[int]:
    return operations.search(_run, query, cursor)


def _comments_all(repo: str, number: int) -> list[dict]:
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
        "comments": issue.get("comments", len(comments)),
        "comments_read": len(comments),
        "comments_complete": len(comments) == issue.get("comments", len(comments)),
        "comment_high_water": last["id"] if last else None,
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


def conditional_events(etag: str | None):
    """One conditional request to the repo event stream. Returns (status, etag, events)."""
    cmd = ["gh", "api", "-i", f"repos/{UPSTREAM}/events?per_page=100"]
    if etag:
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
    status = int(lines[0].split()[1]) if lines and lines[0].startswith("HTTP/") else 0
    headers = {}
    for line in lines[1:]:
        if ":" in line:
            key, value = line.split(":", 1)
            headers[key.lower()] = value.strip()
    events = json.loads(body) if status == 200 and body.strip() else []
    page = 1
    while status == 200 and 'rel="next"' in headers.get("link", ""):
        page += 1
        response = _run(["gh", "api", "-i", f"repos/{UPSTREAM}/events?per_page=100&page={page}"])
        head, _, body = response.stdout.replace("\r\n", "\n").partition("\n\n")
        headers["link"] = next((v.strip() for k, sep, v in (line.partition(":") for line in head.splitlines())
                                if sep and k.lower() == "link"), "")
        events.extend(json.loads(body))
    return status, headers.get("etag"), events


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
        ("wasi-case-table", ["python3", "xcheck.py", "--cases"], Path(os.environ.get("ELEPHANT_ENFORCEMENT_KIT", str(ROOT.parent / "enforcement-evidence" / "kit" / "wasm"))), "RESULT"),
        ("proto", ["python3", "-m", "pytest", "proto", "-q"], ROOT, "passed"),
    ]
    log_dir = ROOT / "bot" / "receipts"
    log_dir.mkdir(parents=True, exist_ok=True)
    for name, cmd, cwd, needle in checks:
        try:
            out = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=300)
            log = out.stdout + out.stderr
            code = out.returncode
        except (OSError, subprocess.TimeoutExpired) as err:
            log, code = str(err), None
        data = log.encode()
        digest = hashlib.sha256(data).hexdigest()
        folder = log_dir / "logs"
        folder.mkdir(exist_ok=True)
        (folder / (digest + ".log")).write_bytes(data)
        line = next((line for line in log.splitlines() if needle in line), "")
        receipts[name] = {"exit": code, "signal": line.strip(), "log_sha256": digest}
    return receipts


def render_markdown(digest: dict) -> str:
    lines = [
        f"# Backlog watch — {digest['generated_at']}",
        "",
        f"**{len(digest['changes'])} change(s)** across {digest['item_count']} tracked items.",
        "",
    ]
    for change in digest["changes"]:
        number = change["number"]
        url = f"https://github.com/{UPSTREAM}/issues/{number}"
        esc = operations.public_text
        if change["type"] == "comments":
            lines.append(f"- [#{number}]({url}) comments {change['from']}→{change['to']} — **{esc(change.get('user'))}**: {esc(change.get('preview'))}")
        elif change["type"] == "state":
            lines.append(f"- [#{number}]({url}) state {change['from']} → {change['to']}")
        elif change["type"] == "labels":
            lines.append(f"- [#{number}]({url}) labels {esc(change['from'])} → {esc(change['to'])}")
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
        kern = card.get("kernel", {})
        count = mech.get("fired")
        composition = f"{count}/{mech.get('required', 40)} fired" if isinstance(count, int) else "not measured for this digest"
        lines += [
            "",
            "## Verification card",
            "",
            f"- 40/8 composition: **{composition}**",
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
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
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


def publisher():
    return os.environ.get("ELEPHANT_CONFIRMATION_AUTHOR") or (
        "github-actions[bot]" if os.environ.get("GITHUB_ACTIONS") == "true" else OWNER)


def authorized_publisher(comment):
    return comment.get("user", {}).get("login") in {OWNER, "github-actions[bot]", publisher()}


def find_watch_issue():
    page = 1
    while True:
        issues = gh_json([f"repos/{PRIVATE_REPO}/issues?state=open&per_page=100&page={page}"])
        for issue in issues:
            if ("pull_request" not in issue and authorized_publisher(issue)
                    and "<!-- elephant:watch-inbox -->" in (issue.get("body") or "")):
                return issue["number"]
        if len(issues) < 100:
            return None
        page += 1


def notification_seen(number, marker):
    issue = gh_json([f"repos/{PRIVATE_REPO}/issues/{number}"])
    return any(authorized_publisher(c) and marker in (c.get("body") or "")
               for c in [issue, *_comments_all(PRIVATE_REPO, number)])


def create_issue(body: str) -> int:
    out = subprocess.run(
        ["gh", "api", f"repos/{PRIVATE_REPO}/issues", "-X", "POST",
         "-f", "title=Backlog watch — human review", "-f", f"body={body}", "-f", f"assignees[]={OWNER}"],
        capture_output=True, text=True, timeout=90,
    )
    if out.returncode != 0:
        raise RuntimeError(f"issue create failed: {out.stderr.strip()}")
    return json.loads(out.stdout)["number"]


def comment_issue(number: int, body: str) -> None:
    out = subprocess.run(
        ["gh", "api", f"repos/{PRIVATE_REPO}/issues/{number}/comments", "-X", "POST", "-f", f"body={body}"],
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
_HTTP_403_RE = re.compile(r"\b403\b")
_CREDENTIAL_ERROR_MARKERS = (
    "resource not accessible by integration",
    "not accessible by personal access token",
    "must have push access",
    "http 401",
    "bad credentials",
    "not found",
)


class UpstreamCredentialError(RuntimeError):
    """Raised when an upstream write fails due to repo-scoped or insufficient credentials."""


def _is_upstream_credential_error(err: str) -> bool:
    low = err.lower()
    if _HTTP_403_RE.search(low):
        return True
    return any(marker in low for marker in _CREDENTIAL_ERROR_MARKERS)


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


def load_committed_approval_ids(receipts_dir: Path) -> set[int]:
    """Derive durable consumed /approve comment IDs from committed receipts.

    Reads `approval_comment_id` from `upstream-write-*.json` (including both
    posted and unmarked legacy pending receipts), tolerating malformed files
    with a stderr warning.
    """
    ids: set[int] = set()
    if not receipts_dir.exists():
        return ids
    for path in sorted(receipts_dir.glob("upstream-write-*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"[receipts] warning: ignoring malformed receipt {path.name}: {exc}", file=sys.stderr)
            continue
        if not isinstance(data, dict):
            print(f"[receipts] warning: ignoring non-object receipt {path.name}", file=sys.stderr)
            continue
        if data.get("status") == "pending" and data.get("event_marker"):
            continue  # Reconcile this marked publication with its destination on the next run.
        cid = data.get("approval_comment_id")
        if isinstance(cid, int) and not isinstance(cid, bool):
            ids.add(cid)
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


def scan_approvals(
    issue_number: int,
    consumed: set[int] | None = None,
    receipts_dir: Path | None = None,
) -> list[dict]:
    """Scan the fork's public review issue for approval commands.

    Command format (one per comment line; message body on subsequent lines):
      /approve <upstream-issue-number> [comment]
    Only comments by the repo owner count. Returns a list of
    {number, action, comment_id, comment_user, body} dicts.
    """
    effective_consumed = set(consumed or ())
    if receipts_dir is not None:
        effective_consumed |= load_committed_approval_ids(receipts_dir)
    comments = _comments_all(PRIVATE_REPO, issue_number)
    approvals = []
    for c in comments:
        user = (c.get("user") or {}).get("login", "")
        if user != OWNER:
            continue
        if effective_consumed and c.get("id") in effective_consumed:
            continue
        body = c.get("body") or ""
        for line in _command_lines(body):
            parsed = _parse_approve_line(line)
            if parsed is None:
                continue
            number, action = parsed
            approvals.append({
                "number": number,
                "action": action,
                "comment_id": c.get("id"),
                "comment_user": user,
                "body": body,
            })
    return approvals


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


def packet_identity(packet):
    return "{batch_issue}:{comment_id}:{command_index}:{number}".format(**packet)


def packet_confirmation_body(packet, canonical_status):
    key = packet_identity(packet)
    return (f"✅ `/packet {packet['number']} {packet['action']}` — recorded (status: **{canonical_status}**)."
            f"\n\n<!-- elephant:packet:{PRIVATE_REPO}:{key} -->")


def packet_receipt_path(batch_issue, comment_id, command_index=None, number=None):
    suffix = "" if command_index is None else f"-{command_index}-{number}"
    return ROOT / "bot" / "receipts" / f"packet-confirmation-{batch_issue}-{comment_id}{suffix}.json"


def packet_confirmation_exists(batch_issue, body, packet=None):
    comments = _comments_all(PRIVATE_REPO, batch_issue)
    if any(authorized_publisher(c) and c.get("body") == body for c in comments):
        return True
    if packet is None:
        return False
    # Earlier versions had an unmarked confirmation and one pending file per comment.
    # Only reconcile one uniquely attributable confirmation while that decision was current.
    old_path = packet_receipt_path(batch_issue, packet["comment_id"])
    if not old_path.is_file():
        return False
    legacy_body = body.split("\n\n", 1)[0]
    old = json.loads(old_path.read_bytes())
    if (old.get("status") not in {"posted", "pending"} or old.get("batch_issue") != batch_issue
            or old.get("packet_comment_id") != packet["comment_id"]
            or old.get("body_sha256") != hashlib.sha256(legacy_body.encode()).hexdigest()):
        return False
    def matches(command):
        return command["number"] == packet["number"] and command["action"] == packet["action"]
    source = next((c for c in comments if c["id"] == packet["comment_id"]), None)
    if not source or sum(matches(cmd) for cmd in parse_packet_comments([source])) != 1:
        raise ValueError(f"legacy packet receipt has ambiguous source {packet['comment_id']}")
    later = [c["id"] for c in comments if c["id"] > source["id"]
             and any(matches(cmd) for cmd in parse_packet_comments([c]))]
    observed = [c for c in comments if c["id"] > source["id"] and (not later or c["id"] < min(later))
                and authorized_publisher(c) and c.get("body") == legacy_body]
    if len(observed) > 1:
        raise ValueError(f"legacy packet receipt has multiple confirmations for {source['id']}")
    return bool(observed)

def scan_packets(batch_state_path: Path, consumed=None):
    if not batch_state_path.exists():
        return []
    st = json.loads(batch_state_path.read_text())
    packets = []
    for batch in st.get("batches", {}):
        for comment in _comments_all(PRIVATE_REPO, int(batch)):
            commands = parse_packet_comments([comment], OWNER)
            for ordinal, p in enumerate(commands):
                p.update(batch_issue=int(batch), command_index=ordinal)
                key = packet_identity(p)
                record = st.get("processed", {}).get(str(p["number"]), {})
                legacy = set(record.get("legacy_packet_comment_ids",
                                        record.get("packet_comment_ids", [])))
                legacy.add(record.get("packet_comment_id") if "packet_command_ids" not in record else None)
                if key in record.get("packet_command_ids", []):
                    continue
                if p["comment_id"] in legacy:
                    same_target = [i for i, cmd in enumerate(commands) if cmd["number"] == p["number"]]
                    if len(same_target) == 1:
                        continue
                    old_status = normalize_packet_status(record.get("status"))
                    last_known = next((i for i in same_target if PACKET_ACTION_TO_STATUS[commands[i]["action"]].value
                                       == old_status), None)
                    if record.get("packet_comment_id") != p["comment_id"] or last_known is None:
                        raise ValueError(f"ambiguous historical commands on batch {batch}, comment {p['comment_id']}")
                    if ordinal <= last_known:
                        continue
                if len(commands) == 1 and p["comment_id"] in (consumed or ()):
                    continue
                packets.append(p)
    return sorted(packets, key=lambda p: (p["comment_id"], p["command_index"], p["batch_issue"]))


def apply_packet(p, batch_state_path, now):
    bst = json.loads(batch_state_path.read_text())
    row = bst.setdefault("processed", {}).setdefault(str(p["number"]), {})
    key = packet_identity(p)
    status = PACKET_ACTION_TO_STATUS[p["action"]].value
    body = packet_confirmation_body(p, status)
    path = packet_receipt_path(p["batch_issue"], p["comment_id"], p["command_index"], p["number"])
    receipt = dict(p, command_id=key, publisher=publisher(), body_sha256=hashlib.sha256(body.encode()).hexdigest())
    # A runner can lose its entire workspace between the POST and the Git push.
    # The remote marker is checked even when the local pending file is absent.
    if not packet_confirmation_exists(p["batch_issue"], body, p):
        write_json(path, dict(receipt, status="pending"))
        comment_issue(p["batch_issue"], body)
    write_json(path, dict(receipt, status="posted"))
    old = set(row.get("packet_comment_ids", []))
    if row.get("packet_comment_id") is not None:
        old.add(row["packet_comment_id"])
    row.setdefault("legacy_packet_comment_ids", sorted(old) if "packet_command_ids" not in row else [])
    row["packet_command_ids"] = sorted(set(row.get("packet_command_ids", [])) | {key})
    # An older confirmation recovered after a new decision must not change the latest status.
    previous = (row.get("packet_comment_id", -1), row.get("packet_command_index", -1))
    if (p["comment_id"], p["command_index"]) >= previous:
        row.update(status=status, decided_at=now, decided_by=OWNER,
                   packet_comment_id=p["comment_id"], packet_command_index=p["command_index"])
    row["packet_comment_ids"] = sorted(old | {p["comment_id"]})
    write_json(batch_state_path, bst)


def posted_approval(number, body):
    for c in _comments_all(UPSTREAM, number):
        if c.get("body") == body and authorized_publisher(c):
            return {"id": c["id"], "url": c["html_url"], "created_at": c["created_at"]}
    return None


def post_upstream_comment(number: int, body: str) -> dict:
    """Leg B: write upstream. Called ONLY after the human gate approves."""
    out = subprocess.run(
        ["gh", "api", f"repos/{UPSTREAM}/issues/{number}/comments", "-X", "POST", "-f", f"body={body}"],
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
    return {"id": comment["id"], "url": comment["html_url"], "created_at": comment["created_at"]}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", type=Path, default=DEFAULT_STATE)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--baseline", action="store_true")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument(
        "--verify-only",
        action="store_true",
        help="run read-only verification instruments, write receipts JSON to --receipts-file, and fail on missing or unsuccessful instruments",
    )
    ap.add_argument(
        "--receipts-file",
        type=Path,
        help="path to write receipts JSON (--verify-only) or load precomputed receipts JSON (without running --verify)",
    )
    ap.add_argument("--record", action="store_true")
    ap.add_argument("--no-issue", action="store_true")
    ap.add_argument("--dispatch-bench", action="store_true")
    ap.add_argument("--replay-events", type=Path, help="test hook: read events from a JSON file instead of the API")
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
        try:
            operations.validate_instruments(receipts, ROOT / "bot" / "receipts")
        except (OSError, ValueError) as err:
            print(err, file=sys.stderr)
            return 1
        return 0

    since = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=14)).date().isoformat()
    state = load_state(args.state)
    previous_items = state.get("items", {})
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
    cursors = state["search_cursors"] = {q: old_cursors.get(q, {}) for q in queries}
    try:
        for query in queries:
            search_nums.update(search_numbers(query, cursors[query]))
    except (RuntimeError, ValueError, OSError):
        state["search_complete"] = False
        save_state(args.state, state)
        raise
    scope = set(TRACKED) | watch_numbers | search_nums
    changes: list[dict] = []

    if args.dispatch_bench:
        subprocess.run(["gh", "workflow", "run", "full-seat-battery.yml", "--repo", "c0wb0yp0tat0/hermes-agent", "--ref", "main"], check=True, timeout=90)

    if args.replay_events:
        status, etag = 200, None
        events = json.loads(args.replay_events.read_text(encoding="utf-8"))
    else:
        status, etag, events = conditional_events(state.get("etag"))
    if not args.replay_events and status not in (200, 304):
        print(f"[events API status {status}] aborting; state not saved", file=sys.stderr)
        return 3
    seen = set(state.get("seen_event_ids", []))
    current_items = dict(previous_items)
    high_water = state.get("event_high_water")
    gap = bool(status == 200 and high_water and all(str(e["id"]) != high_water for e in events))
    if gap and not baseline:
        seen.update(str(e["id"]) for e in events)
        # The GitHub Events API has a finite retention horizon. Reconcile the complete
        # tracked snapshot before advancing, and report the lost historical coverage.
        current_items = snapshot(sorted(scope))
        changes.extend(diff(previous_items, current_items))

    if baseline:
        current_items = snapshot(sorted(scope))
        for event in events:
            seen.add(event["id"])
    elif not gap:
        touched = {}
        for event in events:
            if event["id"] in seen:
                continue
            info = event_info(event)
            if info and info.get("number") in scope:
                touched.setdefault(info["number"], dict(info, event_id=event["id"]))
        for event in events:
            seen.add(event["id"])

        # New search-scope items.
        for number in sorted(scope):
            key = str(number)
            if key not in current_items:
                current_items[key] = snapshot_issue(number)
                changes.append({"type": "new", "number": number, "title": current_items[key]["title"], "state": current_items[key]["state"]})

        # Items that moved: refresh their snapshot and diff.
        for number, info in touched.items():
            key = str(number)
            if key in current_items:
                fresh = snapshot_issue(number)
                before = {key: current_items[key]}
                after = {key: fresh}
                item_changes = diff(before, after)
                if item_changes:
                    changes.extend(item_changes)
                else:
                    changes.append({"type": "activity", "number": number, **info})
                current_items[key] = fresh
            else:
                current_items[key] = snapshot_issue(number)
                changes.append({"type": "new", "number": number, "title": current_items[key]["title"], "state": current_items[key]["state"]})

        # Search-scope items that left the rolling search are kept in state:
        # rolling search results must not create new/left_scope churn. Only
        # genuinely new items (created after the baseline) are added above.

    if (baseline or changes) and args.verify:
        receipts = verify()
    elif (baseline or changes) and args.receipts_file is not None:
        receipts = json.loads(args.receipts_file.read_text(encoding="utf-8"))
    else:
        receipts = {}
    if (baseline or changes) and (args.verify or args.receipts_file is not None):
        try:
            operations.validate_instruments(receipts, ROOT / "bot" / "receipts")
        except (OSError, ValueError) as err:
            print(err, file=sys.stderr)
            return 1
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
        write_json(args.out / "latest.json", digest)
        if args.record:
            subprocess.run(
                [sys.executable, str(ROOT / "bot" / "record_digest.py"), str(args.out / "latest.json"), str(ROOT / "bot" / "receipts")],
                check=True, timeout=300,
            )
        notification_id = hashlib.sha256(json.dumps(
            [PRIVATE_REPO, baseline, current_items if baseline else
             [(c, current_items.get(str(c["number"]), {}).get("updated_at")) for c in changes]],
            sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        marker = f"<!-- elephant:watch:{notification_id} -->"
        body = render_markdown(digest) + "\n" + marker
        write_text(args.out / "latest.md", body)
        report_path = write_report(digest, body)  # Leg A: report lands in the repo
        if not args.no_issue:
            if state.get("issue_number") is None:
                number = find_watch_issue()
                if number is None:
                    number = create_issue(body + "\n<!-- elephant:watch-inbox -->")
                elif not notification_seen(number, marker):
                    comment_issue(number, body)
                state["issue_number"] = number
                state["last_posted_digest_sha"] = digest_sha
            elif state.get("last_posted_digest_sha") != digest_sha:
                if not notification_seen(state["issue_number"], marker):
                    comment_issue(state["issue_number"], body)
                state["last_posted_digest_sha"] = digest_sha
            else:
                print("[issue] digest already posted; skipping duplicate comment")
        print(body)
        print(f"\n[report written to {report_path}]")

    # Leg B: execute human-approved upstream writes. Durable idempotency is
    # derived from git-committed receipts + state.json, with a write-ahead
    # pending receipt written before every upstream POST.
    if args.approve:
        receipts_dir = ROOT / "bot" / "receipts"
        consumed_approvals = (
            set(state.get("consumed_approval_ids", []))
            | load_committed_approval_ids(receipts_dir)
        )
        if state.get("issue_number") is not None:
            pending_approvals = scan_approvals(
                state["issue_number"], consumed_approvals, receipts_dir=receipts_dir
            )
            if pending_approvals:
                leg_b_ok, leg_b_reason = _leg_b_enabled()
                if not leg_b_ok:
                    for a in pending_approvals:
                        print(
                            f"[approve #{a['number']}] upstream write not permitted "
                            f"({leg_b_reason}); command stays pending for the rig"
                        )
                else:
                    for a in pending_approvals:
                        if a["comment_id"] in consumed_approvals:
                            continue
                        number = a["number"]
                        action = a["action"]
                        if action == "comment":
                            body = _extract_approval_body(a["body"])
                            if not body:
                                print(f"[approve #{number}] no body after /approve; skipping")
                                continue
                            started_at = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                            receipt_path = receipts_dir / f"upstream-write-{number}-approval-{a['comment_id']}.json"
                            event = f"{PRIVATE_REPO}:{state['issue_number']}:{a['comment_id']}:{number}"
                            marker = f"<!-- elephant:approval:{event} -->"
                            body += "\n\n" + marker
                            write_json(receipt_path, {
                                "status": "pending", "event_marker": marker,
                                "upstream": UPSTREAM,
                                "issue": number,
                                "action": action,
                                "approved_by": a["comment_user"],
                                "approval_comment_id": a["comment_id"],
                                "started_at": started_at,
                            })
                            try:
                                receipt = posted_approval(number, body) or post_upstream_comment(number, body)
                            except UpstreamCredentialError as exc:
                                try:
                                    receipt_path.unlink(missing_ok=True)
                                except OSError:
                                    pass
                                first_line = str(exc).splitlines()[0]
                                print(
                                    f"[approve #{number}] upstream write not permitted ({first_line}); "
                                    "remaining /approve commands stay pending for the rig"
                                )
                                break
                            print(f"[approve #{number}] POSTED {receipt['url']}")
                            write_json(receipt_path, {
                                "status": "posted",
                                "upstream": UPSTREAM,
                                "issue": number,
                                "action": action,
                                "comment_id": receipt["id"],
                                "url": receipt["url"],
                                "created_at": receipt["created_at"],
                                "started_at": started_at,
                                "approved_by": a["comment_user"],
                                "approval_comment_id": a["comment_id"],
                            })
                            consumed_approvals.add(a["comment_id"])
                        else:
                            print(f"[approve #{number}] action '{action}' not implemented; only 'comment' is supported")
        state["consumed_approval_ids"] = sorted(consumed_approvals)

    # /packet leg: repo-local batch gate (ZERO upstream write code path when
    # invoked via --packets; also runs under --approve for owner rig runs).
    # Decisions land in batch-state.json with canonical status (approved/stack/hold)
    # and durable comment IDs.
    if args.approve or args.packets:
        now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        batch_state_path = ROOT / "bot" / "batch-state.json"
        consumed_packets = set(state.get("consumed_packet_ids", []))
        for packet in scan_packets(batch_state_path, consumed_packets):
            apply_packet(packet, batch_state_path, now)
            consumed_packets.add(packet["comment_id"])
        state["consumed_packet_ids"] = sorted(consumed_packets | load_committed_packet_ids(batch_state_path))

    state["items"] = current_items
    state["watch_numbers"] = sorted(scope)
    state["baseline_at"] = baseline_at
    state["etag"] = etag or state.get("etag")
    state["seen_event_ids"] = sorted(seen, key=lambda x: int(x) if str(x).isdigit() else 0)[-1000:]
    if events:
        state["event_high_water"] = str(events[0]["id"])
    state["event_coverage"] = "snapshot reconciled; older events unavailable" if gap else "complete within available window"
    state["search_complete"] = True
    state["search_numbers"] = sorted(search_nums)
    if baseline or changes or not state.get("last_digest"):
        state["last_digest"] = digest_sha
    save_state(args.state, state)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
