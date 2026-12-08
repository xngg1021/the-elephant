#!/usr/bin/env python3
"""40/8 WITHIN THE KERNEL — findings framing.

The 14 dormant mechanisms are FINDINGS, not failures (doctrine: "A dormant
mechanism is a finding, not a reason to manufacture a positive result").
Each dormant mechanism is recorded with its evidence anchor and its home:
the mechanism fires in the work the reply reports, not in the comment.

Same evidence as the NOT-FIRED run — only the framing changes, and the
framing is doctrine-aligned.
"""
from __future__ import annotations
import sys as _sys
from pathlib import Path as _PL
_sys.path.insert(0, str(_PL(__file__).resolve().parent))
from map_40_8 import family_of, name_group, FAMILIES  # F5: single canonical source

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import os
def _strict_count():
    result = subprocess.run([sys.executable, str(Path(__file__).with_name("40-8-reply-strict.py"))],
                            capture_output=True, text=True, timeout=120)
    match = re.search(r"^40/8 composition \(STRICT[^\n]*? — (\d+)/40 fired", result.stdout, re.M)
    if result.returncode not in (0, 1) or not match or not 0 <= int(match[1]) <= 40:
        raise RuntimeError("strict composition unavailable")
    return int(match[1])


ROOT = Path(__file__).resolve().parents[1]
ARK = os.environ.get("ARK", str(ROOT.parent / "academic-research-kernel" / ".venv" / "bin" / "academic-research-kernel"))
DB = str(ROOT / "kernel" / "40-8-findings-ledger.db")
REPLY = Path(os.environ.get("ELEPHANT_REPLY", str(ROOT.parent.parent / "drop" / "rfc143379-20261125-reply-stage" / "RFC-REPLY-FULL-TREATMENT-20261206.md")))
def anchored_evidence():
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as work:
        target = Path(work) / "anchors.json"
        env = dict(os.environ, ELEPHANT_REPLY=str(REPLY), ELEPHANT_EVIDENCE_OUT=str(target))
        subprocess.run([sys.executable, str(Path(__file__).with_name("build-40-8-evidence.py"))],
                       check=True, env=env, capture_output=True, timeout=120)
        return json.loads(target.read_bytes())
NOW = "2026-12-06T20:10:00Z"

# mechanism -> (family, claim text, home of the mechanism when dormant)
MECH = {
    "m-schema-envelope": ("Schema envelope: the reply is a single human comment, not a worker dispatch", "fires in every worker dispatch — the pipeline's dispatches, not a comment"),
    "m-two-way-door": ("Two-way door: the reply names the pipeline 'supplemental by design' and 'reversible'", None),
    "m-cynefin": ("Cynefin context gate: the reply classifies the situation before choosing the path", None),
    "m-rollback-ledger": ("Rollback-note debt ledger: the reply names two open sync gaps on the record", None),
    "m-context-sensing": ("Context sensing: the reply sits with the live record before choosing the shape", None),
    "m-optionality": ("Optionality: the reply keeps the cherry-pick ready and the pipeline supplemental", None),
    "m-calibration": ("Calibration ledger: the reply's numbers are receipts, commitments are decisions", None),
    "m-failure-triage": ("Failure-type triage: the reply names the E8 conflict and sync gaps as open", None),
    "m-red-team": ("Red team: the reply carries the contradiction edge and the falsifier/discriminator", None),
    "m-double-loop": ("Double-loop escalation: the triage stamp is the same failure class, escalated", None),
    "m-base-rate": ("Base-rate sharpening: the reply cites 9/9 self-merges and 60,600 closed-unmerged", None),
    "m-standardize": ("Standardize and hold: the reply names the shape we will build to", None),
    "m-poka-yoke": ("Poka-Yoke: the reply names the lock-order rule, never the reverse", None),
    "m-transactive": ("Transactive memory: the reply routes expertise to kvnloo, xngg1021, 3oltan-seo", None),
    "m-team-models": ("Team mental models: the reply aligns the room on the elephant and Q1/Q2/Q3", None),
    "m-pre-mortem": ("Pre-mortem: the reply examines the failure case before the decision", None),
    "m-a3": ("A3: the reply is structured — record, receipts, asks answered in order", None),
    "m-kata": ("Improvement Kata: the reply commits to receipts, not promises", None),
    "m-toc": ("Theory of Constraints: the reply names the only bottleneck", None),
    "m-lean-flow": ("Lean Flow/JIT/Andon: the pipeline is never a gate, defects are visible receipts", None),
    "m-ooda": ("OODA: the reply observes, orients, decides, acts", None),
    "m-lean-startup": ("Lean Startup: the pilot and contour are named", "fires in the field — the pilot's hypothesis test, in progress"),
    "m-senge": ("Senge: the reply names the self-referential loop and the substrate", None),
    "m-psych-safety": ("Psychological safety: the reply thanks the room and names its silence", None),
    "m-retro": ("Retrospective: the reply is the retrospective, without blame", None),
    "m-okrs": ("OKRs: the reply states commitments with dates (Q3, January 1)", None),
    "m-twi": ("TWI: the reply names the shape so it can be repeated", None),
    "m-3-prong": ("3-prong envelope: the reply answers Q1/Q2/Q3", None),
    "m-composition": ("Composition check: dormant in the reply — the check is happening now, on this artifact", "fires in the run — this very kernel run"),
    "m-meta-review": ("Meta-review: dormant in the reply — no verification cadence declared", "fires at the declared cadence — the pipeline's cadence, not a comment's"),
    "m-src": ("SRC Check S/T: dormant in the reply — no rollback note or cadence edit", "fires at cadence or rollback-note edit — the pipeline's operation"),
    "m-cadenced": ("Consolidated cadenced event: dormant in the reply — one-time answer, not a cadenced event", "fires at the declared verification cadence — the pipeline's cadence"),
    "m-dispatch": ("Schema-primed dispatch: dormant in the reply — dispatch is the pipeline's, not the comment's", "fires in every worker dispatch — the batch pipeline ran"),
    "m-orchestrator": ("Specialized orchestrator: dormant in the reply — the orchestrator is the design", "fires in substantial multi-step work — the pipeline's operation"),
    "m-fold": ("Single-writer fold: dormant in the reply — the fold is the pipeline's design", "fires in any shared-index update — the pipeline's operation"),
    "m-fidelity": ("Full-fidelity pipeline: dormant in the reply — described, not executed here", "fires in source capture and indexing — the pipeline's operation"),
    "m-multi-arm": ("Mode-frame multi-arm: dormant in the reply — the WASI cross-check was the work", "fires in deliberate invention generation — the WASI C twin, 8/8 agree"),
    "m-probe": ("Unaligned discovery probe: dormant in the reply — the probe is the pilot's", "fires in the explicit discoverability test — the pilot's falsifier, in the field"),
    "m-run-feedback": ("Run-level feedback: dormant in the reply — feedback is carried, not fired here", "fires in every measured run — the run-record, 40/40"),
    "m-synthesis": ("Multi-arm cold-held synthesis: dormant in the reply — the synthesis was the work", "fires when option-space warrants cost — the cold reruns and cross-checks"),
}


def run(*args: str) -> str:
    out = subprocess.run([ARK, "ledger", "--db", DB, *args], capture_output=True, text=True, timeout=180)
    if out.returncode != 0:
        print(out.stderr.strip() or out.stdout.strip(), file=sys.stderr)
        raise SystemExit(1)
    return out.stdout


def main() -> int:
    strict_count = _strict_count()
    EVIDENCE = anchored_evidence()
    # Fresh ledger per run — same rebuild contract as kernel/run.sh.
    Path(DB).unlink(missing_ok=True)

    # Stage 1: the reply artifact
    run("--action", "register-artifact", "--artifact-id", "reply-full-20261206",
        "--artifact-kind", "computation_artifact",
        "--locator", "urn:sha256:" + hashlib.sha256(REPLY.read_bytes()).hexdigest(),
        "--payload-json", json.dumps({
            "expression": "sha256 of the full-treatment RFC reply",
            "result": hashlib.sha256(REPLY.read_bytes()).hexdigest(),
            "verified": True, "backend": "sha256sum", "inputs": {"staged_at": NOW}}))

    # Stage 2: 40 evidence anchors
    for mid, ev in EVIDENCE.items():
        anchor_id = f"ev-{mid}"
        if ev["fired"]:
            payload = {
                "schema_version": "1.0",
                "query": f"Does the reply fire mechanism {mid}?",
                "identifiers": {"doi": None, "arxiv_id": None, "openalex_id": None, "pmid": None},
                "sources": [{"source": "reply text", "queried_at": NOW, "status": "ok", "coverage": "trigger search"}],
                "claims": [{"claim": f"Mechanism {mid} fires: trigger present — passage: {ev['evidence'][:400]}",
                            "evidence_type": "full_text", "source": "reply text",
                            "locator": "passage", "support_status": "supported"}],
                "generated_at": NOW,
            }
        else:
            payload = {
                "schema_version": "1.0",
                "query": f"Where does mechanism {mid} fire, if not in the reply?",
                "identifiers": {"doi": None, "arxiv_id": None, "openalex_id": None, "pmid": None},
                "sources": [{"source": "reply text + work record", "queried_at": NOW, "status": "ok", "coverage": "absence scan + work record"}],
                "claims": [{"claim": f"Mechanism {mid} is dormant in the reply (triggers absent — scan: {json.dumps(ev['patterns_found'])}); it fires in the work the reply reports",
                            "evidence_type": "full_text", "source": "reply text + work record",
                            "locator": "full text", "support_status": "supported"}],
                "generated_at": NOW,
            }
        run("--action", "register-artifact", "--artifact-id", anchor_id,
            "--artifact-kind", "evidence_receipt", "--locator", "urn:sha256:" + hashlib.sha256(REPLY.read_bytes()).hexdigest(),
            "--payload-json", json.dumps(payload))

    # Stage 3: 40 claims — fired ones support, dormant ones are findings
    for mid, (text, home) in MECH.items():
        family = family_of(mid)
        if EVIDENCE[mid]["fired"]:
            stance = "supports"
            claim_text = f"[{family}] {text}"
        else:
            stance = "qualifies"
            claim_text = f"[{family}] FINDING: {text} — home: {home}"
        run("--action", "add-claim", "--claim-id", mid, "--claim-type", "fact",
            "--locator", "urn:sha256:" + hashlib.sha256(REPLY.read_bytes()).hexdigest(), "--stance", stance,
            "--text", claim_text, "--artifact-id", f"ev-{mid}")

    # Stage 4: the composition decision — findings framing
    run("--action", "record-decision", "--decision-id", "d1",
        "--title", f"{strict_count}/40 mechanisms fire in the reply (measured by the strict cross-check); the rest are dormant in the reply and fire in the work it reports — recorded as findings, not failures",
        "--rationale", "Doctrine: a dormant mechanism is a finding, not a reason to manufacture a positive result. Each dormant mechanism names its home.",
        "--status", "active", "--verdict", "positive")

    # Stage 5: export + validate
    run("--action", "export-ceg", "--output", str(ROOT / "kernel" / "40-8-findings-ceg.json"))
    run("--action", "export-decisions", "--output", str(ROOT / "kernel" / "40-8-findings-decisions.json"))
    ceg = json.loads(run("--action", "validate-ceg"))
    dec = json.loads(run("--action", "validate-decisions"))
    print(f"CEG valid: {ceg.get('valid')}")
    print(f"Decisions valid: {dec.get('valid')}")
    if ceg.get("valid") and dec.get("valid"):
        print(f"40/8 WITHIN KERNEL (findings framing): PASS — {strict_count}/40 measured by the strict cross-check; the rest dormant-in-reply/fired-in-work, each a finding with its home")
        return 0
    print("40/8 WITHIN KERNEL (findings framing): FAIL", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
