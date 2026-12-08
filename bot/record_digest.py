#!/usr/bin/env python3
"""Record a backlog digest in the academic-research-kernel ledger and emit a
verification card (40/8 composition + kernel verdicts) for the human gate."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import tempfile
import shlex
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


sys.path.insert(0, str(ROOT))
from kernel.exports import validate_pair
try:
    from . import operations
except ImportError:
    import operations


def main() -> int:
    with tempfile.TemporaryDirectory() as work:
        return record(Path(work))


def record(work) -> int:
    if len(sys.argv) != 3:
        print("usage: record_digest.py <digest.json> <receipts-dir>", file=sys.stderr)
        return 2
    digest_path = Path(sys.argv[1])
    receipts_dir = Path(sys.argv[2])
    receipts_dir.mkdir(parents=True, exist_ok=True)
    digest = json.loads(digest_path.read_text(encoding="utf-8"))
    sha = hashlib.sha256(digest_path.read_bytes()).hexdigest()
    short = sha[:12]
    # Machine-path-free locator: the ledger stores repo-relative references,
    # never rig absolutes, so committed exports cannot leak host paths.
    digest_relative = digest_path.relative_to(ROOT).as_posix()
    ark = shlex.split(os.environ.get("ARK", shutil.which("academic-research-kernel") or "academic-research-kernel"))
    db = str(work / "event.db")
    if digest_path.parent.name != "batches":
        operations.validate_instruments(digest.get("receipts", {}), receipts_dir)

    def run(*args: str) -> str:
        out = subprocess.run([*ark, "ledger", "--db", db, *args], capture_output=True, text=True, timeout=180)
        if out.returncode != 0:
            raise RuntimeError(out.stderr.strip() or out.stdout.strip())
        return out.stdout

    run("--action", "register-artifact", "--artifact-id", f"digest-{short}",
        "--artifact-kind", "computation_artifact", "--locator", digest_relative,
        "--payload-json", json.dumps({
            "expression": "sha256 of the backlog watch digest",
            "result": sha,
            "verified": True,
            "backend": "sha256sum",
            "inputs": {"changes": len(digest.get("changes", [])), "items": digest.get("item_count", 0)},
        }))
    run("--action", "add-claim", "--claim-id", f"D{short}", "--claim-type", "decision",
        "--locator", digest_relative, "--stance", "supports",
        "--text", f"Backlog digest {short} requires human review before any upstream action.",
        "--artifact-id", f"digest-{short}")
    run("--action", "record-decision", "--decision-id", f"d-{short}",
        "--title", f"Human review for backlog digest {short}",
        "--rationale", "Read-only upstream digest; no comments, labels, closes, or assignments were written.",
        "--status", "active", "--verdict", "positive")
    run("--action", "export-ceg", "--output", str(receipts_dir / f"digest-{short}-ceg.json"))
    ceg = json.loads(run("--action", "validate-ceg"))
    run("--action", "export-decisions", "--output", str(receipts_dir / f"digest-{short}-decisions.json"))
    decisions = json.loads(run("--action", "validate-decisions"))
    bindings = validate_pair(receipts_dir / f"digest-{short}-ceg.json", receipts_dir / f"digest-{short}-decisions.json")

    # The composition table lives on ops-state (run-record.md), not main:
    # this digest's integrity is its own artifact + kernel receipts, no prose.
    fired = None
    run_record_sha = None

    instruments = digest.get("receipts", {})
    instruments_bad = any(r.get("exit") != 0 for r in instruments.values())

    card = {
        "digest_sha256": sha,
        "run_record": None,
        "run_record_sha256": run_record_sha,
        "mechanisms": {"fired": None, "required": 40,
                "note": "composition table lives on ops-state; this card records digest + kernel integrity only"},
        "kernel": {
            **bindings,
            "ceg_valid": bool(ceg.get("valid")),
            "decisions_valid": bool(decisions.get("valid")),
            "decision_count": decisions.get("decision_count"),
            "event_count": decisions.get("event_count"),
        },
        "instruments": digest.get("receipts", {}),
        "human_gate": "public repository review issue",
    }
    card_path = receipts_dir / f"digest-{short}-card.json"
    card_path.write_text(json.dumps(card, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    # The watch digest owns the canonical latest-card.json; batch digests get
    # their own latest-batch-card.json — no more last-writer-wins collisions
    # between bot/outbox and bot/batches.
    if digest_path.parent.name == "batches":
        (receipts_dir / "latest-batch-card.json").write_text(json.dumps(card, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    else:
        (receipts_dir / "latest-card.json").write_text(json.dumps(card, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"recorded digest {short}; composition not measured ceg={card['kernel']['ceg_valid']} decisions={card['kernel']['decisions_valid']}")
    return 0 if card["kernel"]["ceg_valid"] and card["kernel"]["decisions_valid"] and not instruments_bad else 1


if __name__ == "__main__":
    raise SystemExit(main())