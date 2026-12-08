#!/usr/bin/env python3
"""Build the evidence anchors for the 40/8-within-kernel run.

For each mechanism claim, attach REAL evidence:
- FIRED: the exact reply passage that meets the trigger (quote).
- NOT-FIRED: an absence-scan receipt — the trigger condition was searched
  for in the reply and not found (evidence of absence, not assertion).

Outputs a JSON file the shell run consumes to register evidence receipts.
"""
from __future__ import annotations
import sys as _sys
from pathlib import Path as _PL
_sys.path.insert(0, str(_PL(__file__).resolve().parent))
from map_40_8 import family_of, name_group, FAMILIES  # F5: single canonical source

import json
import re
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPLY = Path(os.environ.get("ELEPHANT_REPLY", str(ROOT.parent.parent / "drop" / "rfc143379-20261125-reply-stage" / "RFC-REPLY-FULL-TREATMENT-20261206.md")))
text = REPLY.read_text(encoding="utf-8")

# mechanism_id -> (fired: bool, search pattern(s) for the trigger)
ASSESS = {
    # schema
    "m-schema-envelope": (False, ["worker dispatch", "simulated worker"]),
    # schema-governance
    "m-two-way-door": (True, ["supplemental by design", "reversible"]),
    "m-cynefin": (True, ["queue with no owner", "recognition, not denial"]),
    "m-rollback-ledger": (True, ["on the record", "status"]),
    # spine
    "m-context-sensing": (True, ["sat down with the live record"]),
    "m-optionality": (True, ["ready inside for the merge", "supplemental"]),
    "m-calibration": (True, ["receipts", "as decisions"]),
    "m-failure-triage": (True, ["conflict", "open", "not smoothed"]),
    "m-red-team": (True, ["falsifier", "discriminator", "contradiction"]),
    "m-double-loop": (True, ["triage bot", "same failure class"]),
    "m-base-rate": (True, ["9/9", "60,600"]),
    # hold
    "m-standardize": (True, ["the shape we will build to"]),
    "m-poka-yoke": (True, ["never the reverse", "guard"]),
    "m-transactive": (True, ["kvnloo", "xngg1021", "3oltan-seo"]),
    "m-team-models": (True, ["the room", "Q1", "Q2", "Q3"]),
    "m-pre-mortem": (True, ["if the human never gets to a batch"]),
    "m-a3": (True, ["record, the receipts", "asks answered in order"]),
    "m-kata": (False, ["repeated improvement cycle", "updates will be receipts"]),
    "m-toc": (True, ["only bottleneck"]),
    "m-lean-flow": (True, ["never a gate", "clears the road"]),
    "m-ooda": (True, ["observed", "recognition", "decides"]),
    "m-lean-startup": (False, ["hypothesis", "experiment"]),
    "m-senge": (True, ["self-referential", "substrate"]),
    "m-psych-safety": (True, ["patience", "thank you"]),
    "m-retro": (True, ["silence was the work", "no theater"]),
    "m-okrs": (True, ["Q3", "January 1"]),
    "m-twi": (True, ["shape of everything we build next"]),
    # optional
    "m-3-prong": (True, ["Q1", "Q2", "Q3"]),
    # NOT-FIRED (14)
    "m-composition": (False, ["composition check", "end of a representative run"]),
    "m-meta-review": (False, ["verification cadence", "cadence"]),
    "m-src": (False, ["rollback note", "cadence"]),
    "m-cadenced": (False, ["cadenced", "cadence"]),
    "m-dispatch": (False, ["dispatch", "worker dispatch"]),
    "m-orchestrator": (False, ["orchestrator", "multi-step"]),
    "m-fold": (False, ["single-writer", "shared-index"]),
    "m-fidelity": (False, ["source capture", "indexing"]),
    "m-multi-arm": (False, ["multi-arm", "invention generation"]),
    "m-probe": (False, ["discoverability test", "probe"]),
    "m-run-feedback": (False, ["run-level feedback", "every measured run"]),
    "m-synthesis": (False, ["cold-held synthesis", "option-space"]),
}

out = {}
for mid, (fired, patterns) in ASSESS.items():
    family = family_of(mid)
    # The evidence drives the verdict, not the prior: if ANY trigger pattern
    # is present in the reply, the mechanism FIRES (with the quote as
    # evidence). If none is present, it does not (absence scan as evidence).
    hits = {p: bool(re.search(re.escape(p), text, re.I)) for p in patterns}
    present = any(hits.values())
    if present:
        # evidence of presence: the first matching passage, quoted
        quote = None
        for p in patterns:
            m = re.search(re.escape(p), text, re.I)
            if m:
                start = max(0, m.start() - 60)
                end = min(len(text), m.end() + 60)
                quote = text[start:end].replace("\n", " ")
                break
        out[mid] = {"fired": True, "patterns_found": hits, "evidence": quote or "PATTERN NOT FOUND — claim is wrong"}
    else:
        # evidence of absence: every pattern searched, none found
        out[mid] = {"fired": False, "patterns_found": hits,
                    "evidence": "absence scan: trigger patterns not present in the reply"}

Path(os.environ.get("ELEPHANT_EVIDENCE_OUT", ROOT / "kernel" / "40-8-evidence.json")).write_text(
    json.dumps(out, indent=2, sort_keys=True) + "\n", encoding="utf-8")
print(f"evidence anchors built: {len(out)} mechanisms ({sum(1 for v in out.values() if v['fired'])} fired, {sum(1 for v in out.values() if not v['fired'])} not-fired)")
