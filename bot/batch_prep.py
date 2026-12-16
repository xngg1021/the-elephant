#!/usr/bin/env python3
"""Batch-prep: turn backlog issues into reviewable conversion packets.

The pipeline (the maintainer's design):
  1. Watch the backlog (backlog_watch.py) — issues land, expecting maintainers.
  2. THIS script: prepare a BATCH of conversion packets — for each issue, what
     the fix shape is, whether it maps to a standalone pure-stdlib plugin, and
     whether the 40/8 + kernel stack needs to be applied more thoroughly first.
  3. The human reviews the batch (private issue / repo page).
  4. Approved packets go to plugin land; the waiting author gets updated.

No credit is taken: the packet names the issue author and their work. The bot
only clears the road. Nothing here writes upstream.

The improver loop: each batch is recorded in the academic-research-kernel
ledger (CEG + decision ledger + 40/8 verification card) via record_digest.py,
so the batch itself is a checked computation artifact, not a loose file.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
from pathlib import Path
import subprocess
import sys

try:
    from . import operations
    from .decisions import PacketStatus, is_decided
except ImportError:
    import operations
    from decisions import PacketStatus, is_decided

UPSTREAM = "NousResearch/hermes-agent"
PRIVATE_REPO = os.environ.get("GITHUB_REPOSITORY") or os.environ.get("ELEPHANT_REPOSITORY") or "c0wb0yp0tat0/the-elephant"
OWNER = PRIVATE_REPO.partition("/")[0]
ROOT = Path(__file__).resolve().parents[1]
BATCHES_DIR = ROOT / "bot" / "batches"
STATE_PATH = ROOT / "bot" / "batch-state.json"

# Area heuristics: label/area -> likely fix shape. Honest guesses, not verdicts.
AREA_SHAPES = {
    "tool/memory": "memory read/write path (tools/memory_tool_store.py family)",
    "area/compression": "compaction/summary path (agent/context_compressor family)",
    "comp/agent": "agent loop / tool execution (agent/*)",
    "comp/tools": "tool surface (tools/*)",
    "tool/file": "file tooling (tools/file_* family)",
    "area/auth": "auth/credential handling (auth.json, provider adapters)",
    "type/security": "security-sensitive surface — needs the full stack before any conversion",
    "type/bug": "bug — fix shape depends on the component labels",
}
STACK_HEAVY_LABELS = {"type/security", "area/auth", "type/regression"}


def _run(cmd: list[str], timeout: int = 90, input: str | None = None) -> subprocess.CompletedProcess:
    out = subprocess.run(cmd, input=input, capture_output=True, text=True, timeout=timeout)
    if out.returncode != 0:
        raise RuntimeError(f"command failed: {' '.join(cmd)}: {out.stderr.strip()[:400]}")
    return out


def gh_json(args: list[str]):
    return json.loads(_run(["gh", "api", *args]).stdout)


def now_utc() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _comments_all(repo: str, number: int) -> list[dict]:
    """All comments for an issue — paginated (per_page=100) until exhausted."""
    return operations.comments(_run, repo, number)


def _label_names(issue: dict) -> set:
    labels = issue.get("labels") or []
    return {l["name"] if isinstance(l, dict) else l for l in labels}


def _priority(issue: dict) -> str:
    names = _label_names(issue)
    for p in ("P0", "P1", "P2", "P3", "P4"):
        if p in names:
            return p
    return "unset"


def fetch_issue(number: int) -> dict:
    """Read only the issue fields used in packet preparation, not approval comments."""
    issue = gh_json([f"repos/{UPSTREAM}/issues/{number}"])
    return {
        "number": number,
        "kind": "pr" if issue.get("pull_request") else "issue",
        "priority": _priority(issue),
        "needs_decision": "needs-decision" in _label_names(issue),
        "is_feature": "type/feature" in _label_names(issue),
        "title": issue["title"],
        "state": issue["state"],
        "labels": sorted(label["name"] for label in issue.get("labels", [])),
        "created_at": issue["created_at"],
        "updated_at": issue["updated_at"],
        "author": (issue.get("user") or {}).get("login", "unknown"),
        "body": (issue.get("body") or "")[:8000],
        "html_url": issue["html_url"],
    }


_REPRO_SECTION = re.compile(
    r"#{1,4}\s*(steps? to reproduce|reproduction|repro\b)", re.I)
_PR_CLOSE = re.compile(r"(close[sd]?|fixe[sd]?)\s+#\d+|/pull/", re.I)


def assess(issue: dict) -> dict:
    """Produce the conversion packet fields for one issue/PR.

    Facts first, heuristics last, and the recommendation is a gate for the
    human, never a verdict. An open PR means the fix already exists as code:
    it gets a merge/reject review recommendation, never a conversion. Repro is
    a section-header heuristic, not evidence that a reproduction was verified.
    Labels contribute only priority and type signals.
    """
    labels = set(issue["labels"])
    shape = None
    for label in sorted(labels):
        if label.startswith(("comp/", "tool/")):
            shape = label
            break
    if shape is None:
        for label in sorted(labels):
            if label in AREA_SHAPES:
                shape = AREA_SHAPES[label]
                break
    if shape is None:
        shape = "unclassified — needs a human read of the body"
    stack_heavy = bool(labels & STACK_HEAVY_LABELS)
    body = issue.get("body", "")
    has_repro = bool(_REPRO_SECTION.search(body))
    pr_close_hint = bool(_PR_CLOSE.search(body))

    kind = issue.get("kind", "issue")
    if kind == "pr":
        recommendation = "pr review"
    elif issue.get("needs_decision"):
        recommendation = "human read required"
    elif issue.get("is_feature"):
        recommendation = "design gate"
    elif has_repro and stack_heavy:
        recommendation = "needs stack work first"
    elif has_repro:
        recommendation = "plugin land"
    else:
        recommendation = "human read required"

    return {
        "number": issue["number"],
        "title": issue["title"],
        "author": issue["author"],
        "labels": issue["labels"],
        "kind": kind,
        "priority": issue.get("priority", "unset"),
        "fix_shape": shape,
        "stack_heavy": stack_heavy,
        "plugin_ready": kind == "issue" and has_repro,
        "has_repro": has_repro,
        "has_patch_hint": pr_close_hint,
        "recommendation": (
            recommendation
        ),
    }


def render_batch(packets: list[dict], generated_at: str) -> str:
    lines = [
        f"# Conversion batch — {generated_at}",
        "",
        f"**{len(packets)} packet(s)** prepared for human review. No credit taken: each packet names its author.",
        "",
    ]
    for p in packets:
        lines += [
            f"## #{p['number']} — {p['title']}",
            "",
            f"- Author: **{p['author']}** · Labels: {', '.join(p['labels']) or 'none'}",
            f"- Fix shape: {p['fix_shape']}",
            f"- Stack-heavy: {'yes' if p['stack_heavy'] else 'no'} · Repro: {'yes' if p['has_repro'] else 'no'} · Patch hint: {'yes' if p['has_patch_hint'] else 'no'}",
            f"- **Recommendation: {p['recommendation']}**",
            "",
        ]
    lines += [
        "---",
        "",
        "To act on a packet, comment on this issue:",
        "",
        "```",
        "/packet <issue-number> approve",
        "/packet <issue-number> stack",
        "/packet <issue-number> hold",
        "```",
        "",
        f"@{OWNER}",
    ]
    return "\n".join(lines)


def render_issue_body(packets: list[dict], generated_at: str, batch_rel: str) -> str:
    """Compact issue body for the human-gate batch issue.

    GitHub caps issue bodies at 65,536 chars; the full packet details live in
    the committed batch file, so the issue carries a one-line summary per
    packet, the command contract, and a pointer to the full file.
    """
    lines = [
        f"# Conversion batch — {generated_at}",
        "",
        f"**{len(packets)} packet(s)** prepared for human review. Full packet details: "
        f"`{batch_rel}` (this repo).",
        "",
        "| # | issue | type | author | recommendation |",
        "|---|---|---|---|---|",
    ]
    for p in packets:
        title = p["title"]
        if len(title) > 72:
            title = title[:69] + "..."
        lines.append(f"| {p['number']} | {title} | {p.get('kind', 'issue')} {p.get('priority', '')} | {p['author']} | {p['recommendation']} |")
    lines += [
        "",
        "To act on a packet, comment on this issue:",
        "",
        "```",
        "/packet <issue-number> approve",
        "/packet <issue-number> stack",
        "/packet <issue-number> hold",
        "```",
        "",
        f"@{OWNER}",
    ]
    body = "\n".join(lines)
    # Defense in depth: never exceed the GitHub body cap.
    if len(body) > 65_500:
        body = body[:65_000] + "\n\n... [truncated: body exceeds GitHub's 65,536-char limit; see the batch file]"
    return body


def find_reusable_batch(state: dict, numbers: list[int]) -> int | None:
    """An open recorded batch issue for the exact packet set, if any."""
    for no, meta in (state.get("batches") or {}).items():
        if meta.get("packets") == numbers and meta.get("open", True):
            return int(no)
    return None


def load_state() -> dict:
    if not STATE_PATH.exists():
        return {"processed": {}}
    return json.loads(STATE_PATH.read_text(encoding="utf-8"))


def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_name(STATE_PATH.name + ".tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(STATE_PATH)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--numbers", type=int, nargs="*", help="explicit issue numbers (else: tracked + open search scope)")
    ap.add_argument("--out", type=Path, default=BATCHES_DIR)
    ap.add_argument("--no-issue", action="store_true", help="write the batch file only, no private-issue comment")
    args = ap.parse_args()

    state = load_state()
    if args.numbers:
        numbers = args.numbers
    else:
        # Default scope: the tracked set plus open tool/memory + compression issues.
        tracked = [143379, 141876, 54572, 72269, 116673, 118, 115, 116, 139606, 121543]
        search = set()
        for q in [
            "repo:NousResearch/hermes-agent is:open label:tool/memory",
            "repo:NousResearch/hermes-agent is:open label:area/compression",
        ]:
            search.update(operations.search(_run, q))
        numbers = sorted(set(tracked) | search)

    packets = []
    for number in numbers:
        key = str(number)
        if is_decided(state["processed"].get(key, {}).get("status")):
            continue  # already decided by the human
        try:
            issue = fetch_issue(number)
        except RuntimeError as e:
            print(f"[skip #{number}] {e}", file=sys.stderr)
            continue
        if issue["state"] != "open":
            continue
        packet = assess(issue)
        packets.append(packet)
        state["processed"][key] = {"status": PacketStatus.PREPARED.value, "prepared_at": now_utc(), "packet": packet}

    if not packets:
        print("no new packets to prepare")
        return 0

    generated_at = now_utc()
    body = render_batch(packets, generated_at)
    args.out.mkdir(parents=True, exist_ok=True)
    stamp = generated_at.replace(":", "").replace("-", "")
    batch_path = args.out / f"batch-{stamp}.md"
    batch_path.write_text(body, encoding="utf-8")
    (args.out / "latest.md").write_text(body, encoding="utf-8")

    # The improver loop: the batch is a computation artifact — record it in
    # the academic-research-kernel ledger (CEG + decision ledger + 40/8 card).
    batch_json = {
        "generated_at": generated_at,
        "item_count": len(packets),
        "changes": packets,
        "receipts": {},
    }
    json_path = args.out / f"batch-{stamp}.json"
    json_path.write_text(json.dumps(batch_json, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (args.out / "latest.json").write_text(json.dumps(batch_json, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    try:
        subprocess.run(
            [sys.executable, str(ROOT / "bot" / "record_digest.py"), str(json_path), str(ROOT / "bot" / "receipts")],
            check=True, timeout=300,
        )
        print("[kernel: batch recorded — CEG + decisions + 40/8 card]")
    except subprocess.CalledProcessError as e:
        print(f"[kernel: record failed ({e.returncode}) — batch file still written]", file=sys.stderr)

    state.setdefault("batches", {})
    if not args.no_issue:
        # Reuse an open batch issue created for this exact packet set: the
        # issue number is recorded in state, so re-running batch_prep.py
        # never opens a duplicate review issue.
        reuse = find_reusable_batch(state, numbers)
        if reuse is None:
            issue_body = render_issue_body(packets, generated_at, f"bot/batches/batch-{stamp}.md")
            payload = {"title": f"Conversion batch — {generated_at[:10]}", "body": issue_body, "assignees": [OWNER]}
            out = _run(
                ["gh", "api", f"repos/{PRIVATE_REPO}/issues", "-X", "POST", "--input", "-"],
                input=json.dumps(payload),
            )
            issue = json.loads(out.stdout)
            reuse = issue["number"]
            print(f"[batch issue: {issue['html_url']}]")
        else:
            print(f"[batch issue: reusing #{reuse} for the same packet set]")
        state["batches"][str(reuse)] = {"created_at": generated_at, "packets": numbers, "open": True}

    save_state(state)
    print(body)
    print(f"\n[batch written to {batch_path}]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
