"""Measure a draft, or publish a measured event and bind its receipt to the GitHub comment."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from kernel.exports import validate_pair
from bot.operations import comments

CHECKS = {"40-8-reply-check.py": 40, "40-8-reply-strict.py": 40, "lp-loop-check.py": 14}
DEPENDENCIES = ("map_40_8.py", "check-40-8-map.py", "process-map.md")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def run(cmd, **kwargs):
    return subprocess.run(cmd, capture_output=True, check=True, timeout=120, **kwargs)


def measure(path, ref="origin/ops-state", process_map=None, repo=ROOT):
    commit = run(["git", "-C", str(repo), "rev-parse", "--verify", f"{ref}^{{commit}}"]).stdout.decode().strip()
    bindings, results = {}, {}
    with tempfile.TemporaryDirectory() as temp:
        directory = Path(temp)
        for name in (*DEPENDENCIES, *CHECKS):
            if name == "process-map.md" and process_map:
                data = Path(process_map).read_bytes()
            else:
                data = run(["git", "-C", str(repo), "show", f"{commit}:kernel/{name}"]).stdout
            (directory / name).write_bytes(data)
            bindings[name] = sha(data)
        data = Path(path).read_bytes()
        reply = directory / "reply.md"
        reply.write_bytes(data)
        env = dict(os.environ, ELEPHANT_REPLY=str(reply), ELEPHANT_PROCESS_MAP=str(directory / "process-map.md"))
        run([sys.executable, str(directory / "check-40-8-map.py")], env=env)
        for name, denominator in CHECKS.items():
            result = subprocess.run([sys.executable, str(directory / name)], env=env,
                                    capture_output=True, text=True, timeout=120)
            match = re.search(r"^(?:40/8 composition[^\n]*?|LP-loop check) — (\d+)/(\d+) ", result.stdout, re.M)
            if (result.returncode not in (0, 1) or not match or int(match[2]) != denominator
                    or int(match[1]) > denominator or (result.returncode == 0) != (int(match[1]) == denominator)):
                raise ValueError(f"{name} did not produce a valid measurement (exit {result.returncode})")
            results[name] = {"fired": int(match[1]), "total": denominator, "exit": result.returncode,
                             "stdout_sha256": sha(result.stdout.encode())}
    return {"ops_commit": commit, "body_sha256": sha(data), "inputs": bindings, "measurements": results}


def record(folder, event, url, measurement):
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        def ark(*args):
            run([os.environ.get("ARK", "academic-research-kernel"), "ledger", "--db",
                 str(Path(tmp) / "event.db"), *args])
        payload = {"expression": "sha256 of the measured UTF-8 comment", "result": measurement["body_sha256"],
                   "verified": True, "backend": "sha256", "inputs": {"measurement": json.dumps(measurement, sort_keys=True)}}
        ark("--action", "register-artifact", "--artifact-kind", "computation_artifact", "--artifact-id", event,
            "--locator", url, "--payload-json", json.dumps(payload))
        ark("--action", "add-claim", "--claim-id", "c-" + event, "--claim-type", "decision",
            "--locator", url, "--stance", "supports", "--text", "Measurement completed for this event.", "--artifact-id", event)
        ark("--action", "record-decision", "--decision-id", "d-" + event, "--status", "active", "--verdict", "positive",
            "--title", "Record completed measurements", "--rationale", "The recorded scores describe the measured bytes.")
        graph, decisions = Path(tmp) / "post-ceg.json", Path(tmp) / "post-decisions.json"
        ark("--action", "export-ceg", "--output", str(graph))
        ark("--action", "export-decisions", "--output", str(decisions))
        hashes = validate_pair(graph, decisions)
        for f in (graph, decisions):
            (folder / f.name).write_bytes(f.read_bytes())
    (folder / "measurement.json").write_text(json.dumps(dict(measurement, **hashes, url=url), indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("comment", type=Path)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--issue", required=True, type=int)
    parser.add_argument("--post", action="store_true")
    parser.add_argument("--ops-ref", default="origin/ops-state")
    parser.add_argument("--process-map", type=Path, default=os.environ.get("ELEPHANT_PROCESS_MAP"))
    parser.add_argument("--event", help="distinct publication identifier; defaults to the source body digest")
    args = parser.parse_args()
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", args.repo) or args.issue < 1:
        parser.error("invalid GitHub repository or issue")
    source = args.comment.read_bytes()
    thread = f"https://github.com/{args.repo}/issues/{args.issue}"
    event = sha(json.dumps([args.repo, args.issue, args.event or sha(source)]).encode())
    if not args.post:
        print(json.dumps(measure(args.comment, args.ops_ref, args.process_map), indent=2))
        return 0
    marker = f"<!-- elephant:publication:{event} -->"
    body = source.decode("utf-8") + "\n\n" + marker
    with tempfile.TemporaryDirectory() as tmp:
        payload = Path(tmp) / "published.md"
        payload.write_bytes(body.encode())
        checked = measure(payload, args.ops_ref, args.process_map)
        # The same gates and export validators run before any external write.
        record(Path(tmp) / "preflight", event, thread, checked)
    author = run(["gh", "api", "user", "--jq", ".login"], text=True).stdout.strip()
    previous = [r for r in comments(lambda cmd: run(cmd, text=True), args.repo, args.issue)
                if r["user"]["login"] == author and marker in r.get("body", "")]
    if len(previous) > 1 or (previous and previous[0]["body"] != body):
        raise ValueError("conflicting prior publication for the same event")
    posted = previous[0] if previous else json.loads(run(
        ["gh", "api", f"repos/{args.repo}/issues/{args.issue}/comments", "-X", "POST", "--input", "-"],
        input=json.dumps({"body": body}).encode()).stdout)
    if posted["body"] != body or posted["user"]["login"] != author:
        raise ValueError("GitHub publication does not match the measured text or author")
    record(ROOT / "bot" / "receipts" / "posts" / event, event, posted["html_url"], checked)
    print(posted["html_url"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
