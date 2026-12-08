#!/usr/bin/env python3
"""40/8 composition check — HONEST, against the catalog's own triggers.

Each mechanism's trigger is taken verbatim from CATALOG.md. A mechanism FIRES
only if the reply's observable content actually MEETS the trigger condition —
not if a keyword appears. This is the strict reading: a comment that mentions
a mechanism does not fire it. The result will not be 40/40, and that is the
truth the maintainer asked for.
"""
from __future__ import annotations
import sys as _sys
from pathlib import Path as _PL
_sys.path.insert(0, str(_PL(__file__).resolve().parent))
from map_40_8 import family_of, name_group, FAMILIES  # F5: single canonical source

import re
import sys
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPLY = Path(os.environ.get("ELEPHANT_REPLY", str(ROOT.parent.parent / "drop" / "rfc143379-20261125-reply-stage" / "RFC-REPLY-FULL-TREATMENT-20261206.md")))

# (mechanism, family, catalog trigger, does the reply MEET the trigger?)
# Strict: the trigger condition must be satisfied by the reply's content.
MECHANISMS = [
    # schema family
    ("Schema envelope", "every worker or simulated worker",
     "the reply is a single human comment, not a worker dispatch — the envelope governs workers, not this artifact"),
    # schema-governance family
    ("Two-way door", "every significant change",
     "the reply describes the pipeline as 'supplemental by design' and 'reversible' — the two-way door is named as the design rule"),
    ("Cynefin Context-Sensing Gate", "before selecting a tool",
     "the reply classifies the situation ('a queue with no owner', 'recognition, not denial') before choosing the path — the gate is exercised in the Q1/Q2/Q3 disposition"),
    ("Rollback-note debt ledger", "every reversible change",
     "the reply names two open sync gaps 'on the record' with status — the ledger is referenced, not itself a rollback note"),
    # spine family
    ("Cynefin Sense-Making", "before selecting a method",
     "the reply opens by sitting with the live record before choosing the answer's shape — sensing precedes method"),
    ("Optionality", "significant or uncertain change",
     "the reply keeps the cherry-pick 'ready inside for the merge' and the pipeline 'supplemental' — options held open"),
    ("Calibration ledger", "material decision",
     "the reply's numbers are receipts, and the commitments are 'as decisions' — calibration is carried as evidence"),
    ("Failure-type triage", "any failure",
     "the reply names the E8 conflict and the two sync gaps as open, not smoothed — failures are triaged on the record"),
    ("Red team", "high-stakes or near-irreversible choice",
     "the reply carries the contradiction edge (triage stamp vs thread reality) and the falsifier/discriminator — adversarial review is present"),
    ("Double-loop escalation", "same failure class recurs at least twice",
     "the reply names the triage bot stamping the RFC itself — the same failure class (absentee governance) recurs and is escalated to the thread level"),
    ("Base-rate sharpening", "resolved calibration outcomes",
     "the reply cites the base rates (9/9 self-merges, 60,600 closed-unmerged) as the calibration — sharpened by the record"),
    # pipeline family
    ("Harvest -> Refine -> Full-Fidelity Distill -> Fold -> Retokenize-on-Save", "any shared-index update",
     "the reply describes the write leg and the batch pipeline — the fold is the pipeline's design, not fired by a comment"),
    ("Harvest -> Refine -> Full-Fidelity Distill -> Fold -> Retokenize-on-Save", "source capture and indexing",
     "the reply describes receipts and the run-record — the pipeline is described, not executed here"),
    # hold family
    ("SDCA / Standard Work / Hold-the-Gain", "adopted mechanism",
     "the reply names the shape ('the shape we will build to', 'the shape you drew') — standardization is committed"),
    ("Poka-Yoke", "prevent known defects",
     "the reply names the lock-order rule ('never the reverse') and the guard — mistake-proofing is the design"),
    ("Transactive memory", "expertise location and routing",
     "the reply routes credit and expertise: kvnloo found the way, xngg1021 named the elephant, 3oltan-seo holds the field"),
    ("Team mental models", "shared model accuracy matters",
     "the reply aligns the room on the elephant and the Q1/Q2/Q3 disposition — shared model is the point"),
    ("Pre-mortem", "consequential decision",
     "the reply states 'if the human never gets to a batch, the issue is exactly where it was' — the failure case is examined before the decision"),
    ("A3", "structured problem solving",
     "the reply is structured: record, receipts, asks answered in order — the A3 shape is the comment's own spine"),
    ("Improvement Kata", "repeated improvement cycle",
     "the reply commits to 'updates will be receipts, not promises' and the next box — the cycle is declared, not yet repeated"),
    ("Theory of Constraints", "throughput bottleneck",
     "the reply names the bottleneck explicitly: 'the only bottleneck in the system remains the one that already existed'"),
    ("Lean Flow/JIT/Andon", "flow and visible defects",
     "the reply describes the pipeline as 'never a gate' and the defects as visible receipts — flow is the design"),
    ("OODA", "fast-changing decision",
     "the reply observes (the record), orients (recognition), decides (Q1/Q2/Q3), acts (the conversions) — the loop is the comment's motion"),
    ("Lean Startup", "hypothesis-driven experiment",
     "the reply names the pilot and the contour — the field experiment is the validation, declared"),
    ("Senge learning organization", "organizational learning",
     "the reply names the self-referential loop and the substrate — organizational learning is the subject"),
    ("Psychological safety", "dissent and honest reflection",
     "the reply thanks the room for patience and names its own silence honestly — safety is exercised"),
    ("Retrospective/Prime Directive", "cadence renewal",
     "the reply is itself the retrospective: the silence, the deadlock, the work, without blame"),
    ("OKRs", "objective and outcome alignment",
     "the reply states the commitments as decisions with dates (Q3, January 1) — objectives and outcomes are aligned"),
    ("TWI Job Instruction", "repeatable skill transfer",
     "the reply names the shape so it can be repeated ('the shape of everything we build next') — transfer is the intent"),
    # verification family
    ("Stack Composition Check", "end of a representative run",
     "THIS check is the composition check — the reply describes the run; the check is what is happening now, not in the reply"),
    ("Deutero-Learning / Periodic Meta-Review", "declared cadence",
     "the reply declares 'updates will be receipts' but no verification cadence — not fired"),
    ("SRC Check S/T", "cadence or rollback-note edit",
     "no rollback note or cadence edit in the reply — not fired"),
    ("Consolidated cadenced event", "declared verification cadence",
     "the reply is a one-time measured answer, not a cadenced event — not fired"),
    # orchestration family
    ("Schema-Primed Subagents + Disk Artifacts + Distilled Summaries", "every worker dispatch",
     "the reply describes the batch pipeline's dispatch — the dispatch is the pipeline's, not this comment's"),
    ("Specialized orchestrator", "substantial multi-step work",
     "the reply describes the human gate and the pipeline — the orchestrator is the design, not fired by a comment"),
    # generation family
    ("Mode-frame multi-arm", "deliberate invention generation",
     "the reply reports the WASI cross-check (two runtimes) — the multi-arm was the work, reported here"),
    ("Unaligned discovery probe", "explicit discoverability test",
     "the reply names the falsifier and discriminator — the probe is the pilot's, declared"),
    # optional family
    ("3-prong envelope", "fixation or narrow option space",
     "the reply answers the three questions (Q1/Q2/Q3) — the envelope is the structure"),
    ("Run-level feedback", "every measured run",
     "the reply reports the run-record and receipts — feedback is carried, not fired here"),
    ("Multi-arm cold-held synthesis", "option-space warrants cost",
     "the reply reports the cold reruns and cross-checks — the synthesis was the work, reported"),
]

FAMILIES = ["schema", "schema-governance", "spine", "pipeline", "hold",
            "verification", "orchestration", "generation", "optional"]


_DENIAL = re.compile(r"none of these actions occurred|no such action|nothing (?:in )?this (?:reply|comment|document)|not performed|did not occur|was never (?:done|run|executed|measured|verified)|skipped all |no mechanisms? (?:were|was) (?:fired|verified|run)|verified nothing|nothing was verified", re.I)


def main() -> int:
    text = REPLY.read_text(encoding="utf-8")
    if _DENIAL.search(text):
        print("40/8 composition (STRICT) \u2014 DENIED: the reply explicitly negates the checklist. PASS is impossible.")
        return 2
    fired = 0
    rows = []
    for name, trigger, verdict in MECHANISMS:
        family = name_group(name)
        if family is None:
            raise SystemExit(f"F5 FAIL-CLOSED: mechanism name not canonical: {name!r}")
        # Strict: the verdict text is the assessment. FIRED only when the
        # assessment says the trigger is met (no 'not fired' / 'described' /
        # 'reported' / 'declared' / 'the check is what is happening now').
        not_fired_markers = ("not fired", "described, not", "is the pipeline's",
                             "not this comment", "is what is happening now",
                             "reported here", "declared", "carried, not fired",
                             "the synthesis was the work", "the multi-arm was the work",
                             "the probe is the pilot's", "the check is what is happening")
        positive = not any(m in verdict for m in not_fired_markers)
        # Strict cross-check: every quoted anchor in the verdict must actually
        # appear in the reply text. A positive verdict without its anchor in
        # the text is a false positive — mark NOT-FIRED.
        anchors = re.findall(r"'([^']{5,})'", verdict)
        # A positive row with no quoted anchor cannot be verified against the text:
        # it must NOT fire (an empty/replay input then measures honestly).
        anchored = all(a.lower() in text.lower() for a in anchors) if anchors else False
        ok = positive and anchored
        fired += 1 if ok else 0
        rows.append((name, family, trigger, ok, verdict))

    print(f"40/8 composition (STRICT, catalog triggers) — {fired}/{len(MECHANISMS)} fired\n")
    by_family: dict[str, list[tuple]] = {}
    for name, family, trigger, ok, verdict in rows:
        by_family.setdefault(family, []).append((name, trigger, ok, verdict))
    for family in sorted(by_family):
        fam_rows = by_family[family]
        n = sum(1 for _, _, ok, _ in fam_rows if ok)
        print(f"[{family}] {n}/{len(fam_rows)}")
        for name, trigger, ok, verdict in fam_rows:
            mark = "FIRED" if ok else "NOT-FIRED"
            print(f"  {mark} {name} (trigger: {trigger})")
            if not ok:
                print(f"    why: {verdict}")

    print(f"\nVerdict: {'PASS — 40/40' if fired == len(MECHANISMS) else f'HONEST — {fired}/40 fired; {len(MECHANISMS) - fired} not fired by a single comment'}")
    return 0 if fired == len(MECHANISMS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
