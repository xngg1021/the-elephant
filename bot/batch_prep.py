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
import hashlib
import json
import os
import re
from pathlib import Path
import subprocess
import sys

try:
    from . import operations, publication_state
    from .decisions import PacketStatus, is_decided
except ImportError:
    import operations
    import publication_state
    from decisions import PacketStatus, is_decided

UPSTREAM = "NousResearch/hermes-agent"
PRIVATE_REPO = os.environ.get("GITHUB_REPOSITORY") or os.environ.get("ELEPHANT_REPOSITORY") or "c0wb0yp0tat0/the-elephant"
OWNER = PRIVATE_REPO.partition("/")[0]
ROOT = Path(__file__).resolve().parents[1]
BATCHES_DIR = Path("bot/batches")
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
    issue = gh_json([f"repos/{UPSTREAM}/issues/{number}"])
    comments = _comments_all(UPSTREAM, number)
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
        "comment_count": len(comments),
        "last_comment": (comments[-1].get("body") or "")[:500] if comments else "",
        "last_comment_user": (comments[-1].get("user") or {}).get("login", "") if comments else "",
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
    if len(body) > 65_400:  # Leave room for the batch marker.
        raise ValueError("batch exceeds the issue body limit; split the packet set")
    return body


def find_reusable_batch(state: dict, numbers: list[int]) -> int | None:
    """An open recorded batch issue for the exact packet set, if any."""
    matches = [int(no) for no, meta in (state.get("batches") or {}).items()
               if set(meta.get("packets", [])) == set(numbers) and meta.get("open", True)]
    if len(matches) > 1:
        raise RuntimeError("multiple recorded batches for the same packet set")
    return matches[0] if matches else None


def batch_marker(numbers: list[int]) -> str:
    # Retry identity excludes the generation time and the local output directory.
    key = json.dumps([PRIVATE_REPO.lower(), UPSTREAM.lower(), sorted(set(numbers))]).encode()
    return f"<!-- elephant-batch:{hashlib.sha256(key).hexdigest()} -->"


def batch_payload(packets: list[dict], generated_at: str, marker: str) -> dict:
    stamp = generated_at.replace(":", "").replace("-", "")
    body = render_issue_body(packets, generated_at, (BATCHES_DIR / f"batch-{stamp}.md").as_posix())
    return {"title": f"Conversion batch — {generated_at[:10]}", "body": f"{body}\n\n{marker}", "assignees": [OWNER]}


def table_packets(body: str) -> list[int]:
    return [int(x) for x in re.findall(r"^\| ([1-9]\d*) \|", body, re.M)]


def legacy_packets(body: str, meta: dict) -> list[int]:
    """Older indexes included filtered candidates. Only published table rows count."""
    stamp = meta["created_at"]
    locator = stamp.replace(":", "").replace("-", "")
    count = re.match(rf"# Conversion batch — {re.escape(stamp)}\n\n\*\*(\d+) packet\(s\)\*\* ", body)
    ids = table_packets(body)
    if (not count or f"`bot/batches/batch-{locator}.md`" not in body
            or not ids or len(ids) != int(count[1]) or len(set(ids)) != len(ids)
            or not set(ids).issubset(meta["packets"])):
        raise RuntimeError("cannot verify legacy batch membership")
    return sorted(ids)


def resolve_batch(state: dict, numbers: list[int], packets: list[dict], marker: str,
                  author: str) -> tuple[int, str] | None:
    """Verify recorded identities and reconcile cold retries before creating."""
    requested = set(numbers)
    batches = state.get("batches", {})
    # A growing search can overlap an old index without being a subset of it.
    pending = {int(no): meta for no, meta in batches.items()
               if meta.get("open", True) and (requested.issubset(meta["packets"])
                   or ("marker" not in meta and requested.intersection(meta["packets"])))}
    found = None
    foreign = False
    page, seen = 1, set()
    while True:
        rows = gh_json([f"repos/{PRIVATE_REPO}/issues?state=all&sort=created&direction=asc&per_page=100&page={page}"])
        if not isinstance(rows, list):
            raise RuntimeError("invalid batch issue page")
        for row in rows:
            no = row.get("number") if isinstance(row, dict) else None
            if type(no) is not int or no <= 0 or no in seen:
                raise RuntimeError("invalid or repeated batch issue number")
            seen.add(no)
            body = (row.get("body") or "").replace("\r\n", "\n")
            meta = pending.pop(no, None)
            if meta is None and marker not in body:
                if (str(no) not in batches and "pull_request" not in row
                        and (row.get("user") or {}).get("login") == author
                        and body.startswith("# Conversion batch — ") and set(table_packets(body)) == requested):
                    raise RuntimeError("unindexed batch with identical rows; restore the ledger before retrying")
                continue
            if (row.get("user") or {}).get("login") != author or "pull_request" in row:
                if meta is not None:
                    raise RuntimeError("recorded batch identity changed")
                foreign = True
                continue
            if meta is not None:
                if row.get("title") != f"Conversion batch — {meta['created_at'][:10]}":
                    raise RuntimeError("recorded batch title changed")
                if "marker" not in meta:
                    meta["packets"] = legacy_packets(body, meta)
                else:
                    header = f"# Conversion batch — {meta['created_at']}\n\n**{len(meta['packets'])} packet(s)** "
                    if (not body.startswith(header) or meta["marker"] != batch_marker(meta["packets"])
                            or not body.endswith(meta["marker"])
                            or meta.get("body_sha256") != hashlib.sha256(body.encode()).hexdigest()):
                        raise RuntimeError("recorded batch identity changed")
                # A decision retires that packet, not every other row in its batch.
                active = {n for n in meta["packets"]
                          if not is_decided(state["processed"].get(str(n), {}).get("status"))}
                if active != requested:
                    if marker in body:
                        raise RuntimeError("conflicting batch identity")
                    continue
            if found or row.get("state") != "open":
                raise RuntimeError("ambiguous or closed batch issue")
            if meta is not None:
                found = (no, meta["created_at"])
                continue
            # A cold retry may run on a different day. Rebuild the original
            # file locator and compare the whole rendered issue before adopting it.
            match = re.match(r"# Conversion batch — (\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ)\n", body)
            if not match:
                raise RuntimeError("invalid batch generation time")
            expected = batch_payload(packets, match[1], marker)
            if row.get("title") != expected["title"] or body != expected["body"]:
                raise RuntimeError("batch issue differs from prepared packets")
            found = (no, match[1])
        if len(rows) < 100:
            break
        page += 1
    if pending:
        raise RuntimeError("recorded batch not visible")
    if foreign and not found:
        raise RuntimeError("batch marker exists but the author or issue identity does not match")
    return found


def load_state() -> dict:
    if not STATE_PATH.exists():
        return {"processed": {}}
    return json.loads(STATE_PATH.read_text(encoding="utf-8"))


def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_name(STATE_PATH.name + ".tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(STATE_PATH)


def archive_inputs(files: dict[Path, bytes]) -> None:
    # A previous attempt may have written either half of the dated pair.
    def check(path, data):
        if path.is_symlink() or path.read_bytes() != data:
            raise RuntimeError(f"conflicting batch input: {path.name}")

    for path, data in files.items():
        if path.exists() or path.is_symlink():
            check(path, data)
    for path, data in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("xb") as stream:
                stream.write(data)
        except FileExistsError:
            check(path, data)


def card_path(sha):
    return ROOT / "bot/receipts" / f"digest-{sha[:12]}-card.json"


def verify_record(archive, input_sha, batch_json):
    card = card_path(input_sha)
    receipts = card.parent
    artifact = f"digest-{input_sha[:12]}"
    if not card.is_file():
        raise RuntimeError("missing batch card; reconcile before retrying")
    saved = json.loads(card.read_bytes())
    kernel = saved["kernel"]
    if (saved["digest_sha256"] != input_sha or not kernel.get("directory")
            or kernel.get("ceg_valid") is not True or kernel.get("decisions_valid") is not True
            or saved["instruments"] != batch_json["receipts"]):
        raise RuntimeError("batch card does not match the original input")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    try:
        from bot.bundles import verify_bundles
        verify_bundles(receipts)
    finally:
        sys.path.pop(0)
    # An older receipt may still point into a disposable --out directory.
    graph = receipts / kernel["directory"] / f"{artifact}-ceg.json"
    anchors = json.loads(graph.read_bytes())["evidence_anchors"]
    paths = [a.get("locator") for a in anchors if a.get("metadata", {}).get("artifact_id") == artifact]
    if paths != [archive.relative_to(ROOT).as_posix()]:
        raise RuntimeError(f"{artifact}: reconcile the archived batch locator before retrying")


def verify_indexed(canonical, saved):
    # Reuse the recorded bytes, never a reconstruction from today's issues.
    sha = saved.get("digest_sha256", "")
    if not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise RuntimeError("missing batch archive digest")
    archive = canonical / f"digest-{sha}.json"
    if archive.is_symlink() or not archive.is_file() or hashlib.sha256(raw := archive.read_bytes()).hexdigest() != sha:
        raise RuntimeError("missing or changed batch archive")
    doc = json.loads(raw)
    if doc.get("publication") != {k: saved[k] for k in ("marker", "body_sha256", "packets")}:
        raise RuntimeError("batch archive does not match the published issue")
    stamp = saved["created_at"].replace(":", "").replace("-", "")
    pair = {"json": raw, "md": render_batch(doc["changes"], saved["created_at"]).encode()}
    files = {archive.name: raw}
    for suffix, data in pair.items():
        path = canonical / f"batch-{stamp}.{suffix}"
        if path.is_symlink() or not path.is_file() or path.read_bytes() != data:
            raise RuntimeError(f"missing or changed batch archive: {path.name}")
        files[path.name] = data
    verify_record(archive, sha, doc)
    return files, pair


def main() -> int:
    canonical = ROOT / BATCHES_DIR
    receipts = ROOT / "bot/receipts"
    ap = argparse.ArgumentParser()
    ap.add_argument("--numbers", type=int, nargs="*", help="explicit issue numbers (else: tracked + open search scope)")
    ap.add_argument("--out", type=Path, default=canonical,
                    help="export directory; ARK inputs and review files stay under bot/batches")
    ap.add_argument("--no-issue", action="store_true", help="write the batch file only, no private-issue comment")
    args = ap.parse_args()
    if canonical.resolve() != ROOT.resolve() / BATCHES_DIR:
        raise RuntimeError("batch archive directory redirects elsewhere")

    state = load_state()
    state.setdefault("processed", {})  # A fresh ledger restore writes {}.
    if args.numbers:
        numbers = sorted(set(args.numbers))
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
    prepared = {}
    for number in numbers:
        key = str(number)
        if is_decided(state["processed"].get(key, {}).get("status")):
            continue  # already decided by the human
        try:
            issue = fetch_issue(number)
        except RuntimeError as e:
            if not args.no_issue:
                raise  # A partial search result must not create a different batch on retry.
            print(f"[skip #{number}] {e}", file=sys.stderr)
            continue
        if issue["state"] != "open":
            continue
        packet = assess(issue)
        packets.append(packet)
        prepared[key] = {"status": PacketStatus.PREPARED.value, "prepared_at": now_utc(), "packet": packet}

    if not packets:
        print("no new packets to prepare")
        return 0

    generated_at = now_utc()
    if not args.no_issue:
        author = gh_json(["user"]).get("login")
        if not author:
            raise RuntimeError("GitHub did not identify the batch author")
        numbers = [p["number"] for p in packets]
        marker = batch_marker(numbers)
        prior_index = {no: meta["packets"] for no, meta in state.get("batches", {}).items()}
        prior = resolve_batch(state, numbers, packets, marker, author)
        if prior:
            reuse, generated_at = prior
            saved = state.get("batches", {}).get(str(reuse))
            if saved:
                if "marker" in saved:
                    originals, pair = verify_indexed(canonical, saved)
                    publication_state.record(ROOT, saved["marker"], author, saved["body_sha256"], str(reuse))
                    if args.out.resolve() != canonical.resolve():
                        copies = {args.out / name: data for name, data in originals.items()}
                        latest = {args.out / f"latest.{ext}": data for ext, data in pair.items()}
                        # An existing latest pair may belong to a newer batch.
                        # Only seed a missing pair or complete a matching partial one.
                        if not all(p.is_file() and not p.is_symlink() for p in latest):
                            copies.update(latest)
                        archive_inputs(copies)
                if any(meta["packets"] != prior_index[no] for no, meta in state["batches"].items()):
                    save_state(state)
                print(f"[batch issue: reusing #{reuse} from {generated_at}]")
                return 0  # Preserve the original preparation time, files and decisions.
        payload = batch_payload(packets, generated_at, marker)
        digest = hashlib.sha256(payload["body"].encode()).hexdigest()
        if prior:
            publication_state.record(ROOT, marker, author, digest, str(reuse))
    state["processed"].update(prepared)
    body = render_batch(packets, generated_at)
    stamp = generated_at.replace(":", "").replace("-", "")
    batch_json = {"generated_at": generated_at, "item_count": len(packets),
                  "changes": packets, "receipts": {}}
    if not args.no_issue:
        batch_json["publication"] = {"body_sha256": digest, "marker": marker, "packets": numbers}
    raw = (json.dumps(batch_json, indent=2, sort_keys=True) + "\n").encode()
    input_sha = hashlib.sha256(raw).hexdigest()
    # --out is a copy. The Issue and the ARK record use only repository paths.
    archive = canonical / f"digest-{input_sha}.json"
    batch_path = args.out / f"batch-{stamp}.md"
    files = {archive: raw, args.out / archive.name: raw}
    for folder in ([args.out] if args.no_issue else [canonical, args.out]):
        files[folder / f"batch-{stamp}.json"] = raw
        files[folder / batch_path.name] = body.encode()
    archive_inputs(files)

    if card_path(input_sha).exists():
        verify_record(archive, input_sha, batch_json)
    else:
        result = subprocess.run([sys.executable, str(ROOT / "bot" / "record_digest.py"),
                                 str(archive), str(receipts)], timeout=300)
        if result.returncode:
            print(f"[kernel: batch not recorded ({result.returncode}), draft retained]", file=sys.stderr)
            return result.returncode
    (args.out / "latest.json").write_bytes(raw)
    (args.out / "latest.md").write_bytes(body.encode())

    state.setdefault("batches", {})
    if not args.no_issue:
        if prior is None:
            publication_state.record(ROOT, marker, author, digest)
            out = _run(
                ["gh", "api", f"repos/{PRIVATE_REPO}/issues", "-X", "POST", "--input", "-"],
                input=json.dumps(payload),
            )
            issue = json.loads(out.stdout)
            reuse = issue.get("number")
            if (type(reuse) is not int or reuse <= 0 or "pull_request" in issue or issue.get("state") != "open"
                    or (issue.get("user") or {}).get("login") != author or issue.get("title") != payload["title"]
                    or (issue.get("body") or "").replace("\r\n", "\n") != payload["body"]):
                raise RuntimeError("created batch does not match the expected issue and author")
            publication_state.record(ROOT, marker, author, digest, str(reuse))
            print(f"[batch issue: {issue['html_url']}]")
        else:
            reuse, _ = prior
            print(f"[batch issue: reusing #{reuse} for the same packet set]")
        state["batches"].setdefault(str(reuse), {
            "created_at": generated_at, "packets": numbers, "open": True, "marker": marker,
            "body_sha256": digest, "digest_sha256": input_sha,
        })

    save_state(state)
    print(body)
    print(f"\n[batch written to {batch_path}]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
