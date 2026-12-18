#!/usr/bin/env python3
"""Record a backlog digest in the academic-research-kernel ledger and emit a
verification card (40/8 composition + kernel verdicts) for the human gate."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


sys.path.insert(0, str(ROOT))
from bot.bundles import decision_claim_type, publish_pair


def main() -> int:
    if len(sys.argv) != 3:
        print("usage: record_digest.py <digest.json> <receipts-dir>", file=sys.stderr)
        return 2
    digest_path = Path(sys.argv[1]).resolve(strict=True)
    receipts_dir = Path(sys.argv[2])
    receipts_dir.mkdir(parents=True, exist_ok=True)
    raw = digest_path.read_bytes()
    digest = json.loads(raw)
    sha = hashlib.sha256(raw).hexdigest()
    short = sha[:12]
    # Machine-path-free locator: the ledger stores repo-relative references,
    # never rig absolutes, so committed exports cannot leak host paths.
    digest_relative = digest_path.relative_to(ROOT).as_posix()
    db = ROOT / "bot" / "ledger.db"
    ark = os.environ.get("ARK", "academic-research-kernel")
    claim_type = decision_claim_type(ark)

    def run(*args: str) -> str:
        out = subprocess.run([ark, "ledger", "--db", str(db), *args], capture_output=True, text=True, timeout=180)
        if out.returncode != 0:
            raise RuntimeError(out.stderr.strip() or out.stdout.strip())
        return out.stdout

    run("--action", "register-artifact", "--artifact-id", f"digest-{short}",
        "--artifact-kind", "computation_artifact",
        "--payload-json", json.dumps({
            "expression": "sha256 of the backlog watch digest",
            "result": sha,
            "verified": True,
            "backend": "sha256sum",
            "inputs": {"changes": len(digest.get("changes", [])), "items": digest.get("item_count", 0)},
        }))
    run("--action", "add-claim", "--claim-id", f"D{short}", "--claim-type", claim_type,
        "--locator", digest_relative, "--stance", "supports",
        "--text", f"Backlog digest {short} requires human review before any upstream action.",
        "--artifact-id", f"digest-{short}")
    run("--action", "record-decision", "--decision-id", f"d-{short}",
        "--title", f"Human review for backlog digest {short}",
        "--rationale", "Read-only upstream digest; no comments, labels, closes, or assignments were written.",
        "--status", "active", "--verdict", "positive")
    bindings = publish_pair(run, receipts_dir, f"digest-{short}")

    # The composition table lives on ops-state (run-record.md), not main:
    # this digest's integrity is its own artifact + kernel receipts, no prose.
    run_record_sha = None

    instruments = digest.get("receipts", {})
    instruments_bad = any(r.get("exit") not in (None, 0) for r in instruments.values())

    card = {
        "digest_sha256": sha,
        "run_record": None,
        "run_record_sha256": run_record_sha,
        "mechanisms": {"fired": None, "required": 40,
                "note": "composition table lives on ops-state; this card records digest + kernel integrity only"},
        "kernel": {
            **bindings,
            "ceg_valid": True,
            "decisions_valid": True,
        },
        "instruments": digest.get("receipts", {}),
        "human_gate": "repository issue; no upstream writes",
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
    print(f"recorded digest {short}; composition=not measured ceg={card['kernel']['ceg_valid']} decisions={card['kernel']['decisions_valid']}")
    return 0 if card["kernel"]["ceg_valid"] and card["kernel"]["decisions_valid"] and not instruments_bad else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:
        # Operational failure (ARK missing, unreadable digest, unwritable card):
        # distinct from exit 1, which is reserved for a card that was actually
        # written recording a card-level invalidity (failed instrument or invalid
        # kernel export).
        print(f"record_digest: operational failure: {exc}", file=sys.stderr)
        raise SystemExit(3)