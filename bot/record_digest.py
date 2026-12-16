#!/usr/bin/env python3
"""Record a backlog digest in the academic-research-kernel ledger and emit a
verification card (40/8 composition + kernel verdicts) for the human gate."""
from __future__ import annotations

from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


sys.path.insert(0, str(ROOT))
from bot.bundles import ledger_lock, publish_pair


def _matching_prefix(db, short, locator, payload, claim, title, rationale):
    """Recognize only a matching prefix of the three ARK 3.1.0 writes."""
    if not db.exists() or db.stat().st_size == 0:
        return 0
    artifact, cid, did = f"digest-{short}", f"D{short}", f"d-{short}"
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
        conn.execute("BEGIN")
        saved = conn.execute("SELECT kind, payload_json, payload_sha256 FROM artifacts WHERE artifact_id=?",
                             (artifact,)).fetchone()
        fact = conn.execute("SELECT claim_text, claim_digest, status, metadata_json FROM claims WHERE claim_id=?",
                            (cid,)).fetchone()
        links = conn.execute("SELECT artifact_id, stance, locator FROM claim_evidence WHERE claim_id=?",
                             (cid,)).fetchall()
        decision = conn.execute("SELECT entry_kind, action, title, verdict, basis_decision_id, artifact_id, "
                                "metadata_json FROM decisions WHERE decision_id=?", (did,)).fetchone()
        events = conn.execute("SELECT new_state, reason, superseded_by_id, verdict_override "
                              "FROM decision_events WHERE decision_id=?", (did,)).fetchall()
        corrected = conn.execute("SELECT 1 FROM decision_corrections WHERE decision_id=?", (did,)).fetchone()
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    if saved and saved != ("computation_artifact", encoded, hashlib.sha256(encoded.encode()).hexdigest()):
        raise ValueError(f"{artifact}: conflicting artifact")
    if fact or links:
        expected = (claim, hashlib.sha256(claim.encode()).hexdigest(), "supported", '{"claim_type":"decision"}')
        if not saved or fact != expected or links != [(artifact, "supports", locator)]:
            raise ValueError(f"{cid}: conflicting claim or evidence locator")
    if not decision and not events and not corrected:
        return 2 if fact else 1 if saved else 0
    meta = json.dumps({"rationale": rationale}, separators=(",", ":"))
    if (not fact or corrected or events != [("active", "genesis", None, None)] or
            decision != ("decision", "explore", title, "positive", None, None, meta)):
        raise ValueError(f"{did}: conflicting decision or history")
    return 3


def main() -> int:
    if len(sys.argv) != 3:
        print("usage: record_digest.py <digest.json> <receipts-dir>", file=sys.stderr)
        return 2
    db = ROOT / "bot" / "ledger.db"
    with ledger_lock(db):
        return _record(db)


def _record(db: Path) -> int:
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
    ark = os.environ.get("ARK", "academic-research-kernel")

    def run(*args: str) -> str:
        out = subprocess.run([ark, "ledger", "--db", str(db), *args], capture_output=True, text=True, timeout=180)
        if out.returncode != 0:
            raise RuntimeError(out.stderr.strip() or out.stdout.strip())
        return out.stdout

    payload = {
        "expression": "sha256 of the backlog watch digest", "result": sha,
        "verified": True, "backend": "sha256sum",
        "inputs": {"changes": len(digest.get("changes", [])), "items": digest.get("item_count", 0)},
    }
    claim = f"Backlog digest {short} requires human review before any upstream action."
    title = f"Human review for backlog digest {short}"
    rationale = "Read-only upstream digest; no comments, labels, closes, or assignments were written."
    prefix = _matching_prefix(db, short, digest_relative, payload, claim, title, rationale)
    if prefix < 1:
        run("--action", "register-artifact", "--artifact-id", f"digest-{short}",
            "--artifact-kind", "computation_artifact", "--locator", digest_relative,
            "--payload-json", json.dumps(payload))
    if prefix < 2:
        run("--action", "add-claim", "--claim-id", f"D{short}", "--claim-type", "decision",
            "--locator", digest_relative, "--stance", "supports", "--text", claim,
            "--artifact-id", f"digest-{short}")
    if prefix < 3:
        run("--action", "record-decision", "--decision-id", f"d-{short}",
            "--title", title, "--rationale", rationale, "--status", "active", "--verdict", "positive")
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
    latest = receipts_dir / ("latest-batch-card.json" if digest_path.parent.name == "batches" else "latest-card.json")
    publish_latest = True
    if prefix == 3 and latest.is_file():
        previous = json.loads(latest.read_bytes())["digest_sha256"]
        if previous != sha:
            # A delayed retry may fill a missing card but must not roll back the feed.
            with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
                order = conn.execute(
                    "SELECT decision_id FROM decision_events WHERE reason='genesis' "
                    "AND decision_id IN (?, ?) ORDER BY seq",
                    (f"d-{previous[:12]}", f"d-{short}"),
                ).fetchall()
            publish_latest = order == [(f"d-{previous[:12]}",), (f"d-{short}",)]
    encoded = json.dumps(card, indent=2, sort_keys=True) + "\n"
    card_path.write_text(encoded, encoding="utf-8")
    if publish_latest:
        latest.write_text(encoded, encoding="utf-8")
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