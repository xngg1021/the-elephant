#!/usr/bin/env python3
"""gate_post — the pre-post gate for hand-commented public posts.

Every public post from this rig runs through the machine BEFORE it lands:
1. 40/8 trio measurement on the exact comment text, including the marker when posting
2. ARK kernel record (artifact -> claim -> decision -> exports -> validations)
3. only then, if --post is given, recover or post the comment and record its URL

Never "chance" the check for intent: the measurement prints as-is; a short
note measures as a short note. The record binds the post to its numbers.
Usage:
  python3 bot/gate_post.py <comment-file.md> \
      --repo c0wb0yp0tat0/the-elephant --issue 6 --process-map <map> [--post]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile

import operations

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from bot.bundles import ledger_lock, publish_pair

ARK = os.environ.get("ARK", "academic-research-kernel")
CHECKERS = ["40-8-reply-check.py", "40-8-reply-strict.py", "lp-loop-check.py"]
DEPENDENCIES = ["map_40_8.py", "check-40-8-map.py"]


def measure(comment_path: Path, ops_ref: str, process_map: Path) -> tuple[dict, dict]:
    commit = subprocess.run(
        ["git", "-C", str(ROOT), "rev-parse", "--verify", "--end-of-options", f"{ops_ref}^{{commit}}"],
        capture_output=True, text=True, check=True, timeout=60).stdout.strip()
    inputs = {}
    with tempfile.TemporaryDirectory(prefix="elephant-measure-") as temp:
        directory = Path(temp)
        for name in [*DEPENDENCIES, *CHECKERS]:
            result = subprocess.run(
                ["git", "-C", str(ROOT), "show", f"{commit}:kernel/{name}"],
                capture_output=True, check=True, timeout=60)
            (directory / name).write_bytes(result.stdout)
            inputs[name] = hashlib.sha256(result.stdout).hexdigest()
        map_bytes = process_map.read_bytes()
        map_path = directory / "process-map.md"
        map_path.write_bytes(map_bytes)
        inputs["process-map.md"] = hashlib.sha256(map_bytes).hexdigest()
        env = dict(os.environ, ELEPHANT_REPLY=str(comment_path), ELEPHANT_PROCESS_MAP=str(map_path))
        validator = subprocess.run([sys.executable, str(directory / "check-40-8-map.py")],
                                   capture_output=True, text=True, env=env, timeout=120)
        if validator.returncode != 0:
            raise RuntimeError(f"map validation failed: {(validator.stderr or validator.stdout).strip()[:300]}")
        out = {}
        for name in CHECKERS:
            r = subprocess.run([sys.executable, str(directory / name)], capture_output=True, env=env, timeout=120)
            stdout = r.stdout.decode("utf-8")
            stderr = r.stderr.decode("utf-8")
            expected = 14 if name == "lp-loop-check.py" else 40
            match = re.search(r"^(?:40/8 composition[^\n]*?|LP-loop check) — (\d+)/(\d+) ", stdout, re.M)
            if (r.returncode not in (0, 1) or not match or int(match[2]) != expected
                    or int(match[1]) > expected or (r.returncode == 0) != (int(match[1]) == expected)):
                raise RuntimeError(f"{name}: invalid measurement (exit {r.returncode}): {(stderr or stdout).strip()[:300]}")
            lines = (stdout or stderr).strip().splitlines()
            out[name] = {"exit": r.returncode, "signal": lines[-1] if lines else "",
                         "stdout_sha256": hashlib.sha256(r.stdout).hexdigest()}
    return out, {"ops_commit": commit, "inputs": inputs}


def completed_record(db: Path, artifact: str, claim: str, decision: str, payload: dict, url: str) -> bool:
    if not db.exists():
        return False
    with sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True) as conn:
        row = conn.execute("SELECT kind, payload_json, payload_sha256 FROM artifacts WHERE artifact_id = ?", (artifact,)).fetchone()
        if row is None:
            return False
        kind, payload_json, digest = row
        if kind != "computation_artifact" or hashlib.sha256(payload_json.encode("utf-8")).hexdigest() != digest:
            raise RuntimeError(f"publication record integrity failure for {artifact}")
        if json.loads(payload_json) != payload:
            raise RuntimeError(f"publication record mismatch for {artifact}")
        event = conn.execute("SELECT new_state, verdict_override FROM decision_events WHERE decision_id = ? ORDER BY seq DESC LIMIT 1",
                             (decision,)).fetchone()
        if (not conn.execute("SELECT 1 FROM claim_evidence WHERE claim_id = ? AND artifact_id = ? AND stance = 'supports' AND locator = ?",
                             (claim, artifact, url)).fetchone()
                or not conn.execute("SELECT 1 FROM decisions WHERE decision_id = ? AND artifact_id = ? AND verdict = 'positive'",
                                    (decision, artifact)).fetchone()
                or event != ("active", None)
                or conn.execute("SELECT 1 FROM decision_corrections WHERE decision_id = ?", (decision,)).fetchone()):
            raise RuntimeError(f"incomplete publication record {artifact}")
    return True


def kernel_record(comment_path: Path, sha: str, url: str, measurements: dict, provenance: dict) -> None:
    with ledger_lock(ROOT / "bot" / "ledger.db"):
        return _kernel_record(comment_path, sha, url, measurements, provenance)


def _kernel_record(comment_path: Path, sha: str, url: str, measurements: dict, provenance: dict) -> None:
    db = ROOT / "bot" / "ledger.db"
    (ROOT / "bot" / "receipts").mkdir(parents=True, exist_ok=True)
    short = sha[:12]
    issue = url.rstrip("/").split("/")[-1] if "issues/" in url else "x"
    legacy_id = f"comment-{short}-i{issue}" if issue != "x" else f"comment-{short}-x"
    if db.exists():
        with sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True) as conn:
            if conn.execute("SELECT 1 FROM artifacts WHERE artifact_id = ?", (legacy_id,)).fetchone():
                raise RuntimeError(f"ambiguous legacy publication record {legacy_id}; reconcile before retry")
    scope = f"i{issue}-{hashlib.sha256(url.encode('utf-8')).hexdigest()[:16]}"
    payload = {"expression": "sha256 of the comment body", "result": sha,
               "verified": True, "backend": "sha256sum",
               "inputs": {"target_url": url, "measurement": json.dumps(measurements, sort_keys=True),
                          "provenance": json.dumps(provenance, sort_keys=True)}}
    artifact, claim, decision = f"comment-{short}-{scope}", f"c-{short}-{scope}", f"d-{short}-{scope}"
    def run(*a):
        return subprocess.run([ARK, "ledger", "--db", str(db), *a], check=True, capture_output=True,
                              text=True, timeout=180).stdout
    if not completed_record(db, artifact, claim, decision, payload, url):
        run("--action", "register-artifact", "--artifact-id", artifact, "--artifact-kind", "computation_artifact",
            "--locator", url, "--payload-json", json.dumps(payload))
        run("--action", "add-claim", "--claim-id", claim, "--claim-type", "decision",
            "--locator", url, "--stance", "supports", "--text", f"Comment {short} measured and recorded before posting.",
            "--artifact-id", artifact)
        run("--action", "record-decision", "--decision-id", decision,
            "--artifact-id", artifact,
            "--title", f"Post comment {short}", "--rationale", "Measured by 40/8 trio and recorded in the kernel before posting.",
            "--status", "active", "--verdict", "positive")
    prefix = f"comment-{short}-{scope}"
    bundle = publish_pair(run, ROOT / "bot" / "receipts", prefix)
    print(f"[kernel] validated final bytes in {bundle['directory']}")
    print(f"[kernel] recorded {short} in {db.name}")


def publication_body(source: str, repo: str, issue: str) -> tuple[str, str]:
    event = hashlib.sha256(json.dumps([repo, issue, source], ensure_ascii=False).encode("utf-8")).hexdigest()
    marker = f"<!-- elephant-publication:{event} -->"
    return f"{source}\n\n{marker}", marker


def publish(repo: str, issue: str, body: str, marker: str) -> str:
    def run(command, **kwargs):
        return subprocess.run(command, capture_output=True, text=True, check=True, timeout=90, **kwargs)
    author = run(["gh", "api", "user", "--jq", ".login"]).stdout.strip()
    if not author:
        raise RuntimeError("GitHub did not identify the publication author")
    previous = [comment for comment in operations.comments(run, repo, issue)
                if (comment.get("user") or {}).get("login") == author
                and marker in (comment.get("body") or "")]
    if len(previous) > 1 or (previous and previous[0].get("body") != body):
        raise RuntimeError("conflicting prior publication for this event")
    if previous:
        return previous[0]["html_url"]
    response = run(["gh", "api", f"repos/{repo}/issues/{issue}/comments", "-X", "POST", "--input", "-"],
                   input=json.dumps({"body": body}, ensure_ascii=False))
    posted = json.loads(response.stdout)
    if posted.get("body") != body or (posted.get("user") or {}).get("login") != author:
        raise RuntimeError("GitHub publication does not match the measured body and author")
    return posted["html_url"]


def publication_receipt(url: str, body: str, marker: str, provenance: dict) -> None:
    directory = ROOT / "bot" / "receipts"
    directory.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(marker.encode("utf-8")).hexdigest()
    path = directory / f"publication-{key}.json"
    data = {"url": url, "body_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(),
            "marker": marker, "provenance": provenance}
    if path.exists():
        if json.loads(path.read_text(encoding="utf-8")) != data:
            raise RuntimeError(f"publication receipt conflicts: {path}")
        return
    with tempfile.TemporaryDirectory(prefix=".publication-", dir=directory) as temp:
        staged = Path(temp) / "receipt.json"
        with staged.open("w", encoding="utf-8") as out:
            json.dump(data, out, indent=2, sort_keys=True)
            out.write("\n")
        os.replace(staged, path)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("comment", type=Path)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--issue", required=True)
    ap.add_argument("--post", action="store_true", help="post after measure + record (default: measure and record without posting)")
    ap.add_argument("--ops-ref", default="origin/ops-state")
    ap.add_argument("--process-map", type=Path, default=os.environ.get("ELEPHANT_PROCESS_MAP"),
                    help="measurement input; required unless ELEPHANT_PROCESS_MAP is set")
    args = ap.parse_args()
    if args.process_map is None:
        ap.error("supply --process-map or ELEPHANT_PROCESS_MAP")

    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", args.repo) or not re.fullmatch(r"[1-9][0-9]*", args.issue):
        ap.error("invalid GitHub repository or issue")
    args.repo = args.repo.lower()
    source = args.comment.read_bytes().decode("utf-8")
    body, marker = publication_body(source, args.repo, args.issue) if args.post else (source, "")
    body_bytes = body.encode("utf-8")
    sha = hashlib.sha256(body_bytes).hexdigest()
    url = f"https://github.com/{args.repo}/issues/{args.issue}"

    with tempfile.TemporaryDirectory(prefix="elephant-comment-") as temp:
        snapshot = Path(temp) / "comment.md"
        snapshot.write_bytes(body_bytes)
        measurements, provenance = measure(snapshot, args.ops_ref, args.process_map)
        print("=== 40/8 measurement (as-is, not chanced) ===")
        for name, m in measurements.items():
            print(f"{name:12s} exit={m['exit']} :: {m['signal']}")
        kernel_record(snapshot, sha, url, measurements, provenance)
    if args.post:
        posted_url = publish(args.repo, args.issue, body, marker)
        publication_receipt(posted_url, body, marker, provenance)
        print(f"[post] {posted_url}")
    else:
        print("[post] skipped (--post not given); record ready")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
