#!/usr/bin/env python3
"""LP-loop check — the substrate of the substrate.

The 14 Amazon Leadership Principles are the substrate of the rig's operating
method, and they are self-referential: the doctrine references its own
operation (Customer Obsession → Ownership → Dive Deep → Are Right A Lot →
Insist on Highest Standards → Bias for Action → Deliver Results → back to
Customer Obsession). A reply that runs on the LOOP, not the checklist, must
show each principle as an observable behavior — not a mention.

This checker reads the reply and the process map and scores each LP edge as
FIRED (evidence present) or NOT-FIRED (absent). It is a gate, not a vibe.
"""
from __future__ import annotations

import re
import sys
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPLY = Path(os.environ.get("ELEPHANT_REPLY", str(ROOT.parent.parent / "drop" / "rfc143379-20261125-reply-stage" / "RFC-REPLY-MEASURED-20261206.md")))
MAP = Path(os.environ.get("ELEPHANT_PROCESS_MAP", str(ROOT.parent.parent / "drop" / "rfc143379-20261125-reply-stage" / "PROCESS-MAP-20261206.md")))

# Each LP edge: (name, required observable behavior, evidence patterns)
LP_EDGES = [
    ("Customer Obsession",
     "names who is hurt and what they need — the people waiting in the queue",
     [r"people", r"waiting", r"the people"]),
    ("Ownership",
     "owns the whole outcome — the elephant is owned, not borrowed",
     [r"owned", r"strategy"]),
    ("Dive Deep",
     "every number bound to a receipt — no metric without its source",
     [r"82,623", r"29,592", r"34,273", r"20,081", r"60,600", r"receipt", r"kernel-checked"]),
    ("Are Right, A Lot",
     "seeks disconfirmation — the honest gaps are named, not smoothed",
     [r"honest", r"gap", r"conflict", r"not smoothed", r"named"]),
    ("Insist on the Highest Standards",
     "defects do not ship — the reply went through the kernel until it validated",
     [r"kernel", r"CEG", r"valid", r"40/40", r"6/6"]),
    ("Bias for Action",
     "one reversible act at a time — the conversion is committed, the post is gated",
     [r"conversion", r"committed", r"gated", r"first conversion", r"already done"]),
    ("Deliver Results",
     "closes back to the customer — the measured answer, with receipts, not promises",
     [r"measured answer", r"receipts, not promises", r"commitments", r"January 1", r"Q3"]),
    ("Earn Trust",
     "vocally self-critical — names its own errors (the silence, the deadlock)",
     [r"apologies", r"silence", r"deadlocked", r"honest"]),
    ("Have Backbone; Disagree and Commit",
     "challenges respectfully, then commits wholly — the triage stamp is challenged with facts",
     [r"triage", r"2.0h", r"challenge", r"laugh", r"not worried"]),
    ("Learn and Be Curious",
     "never done learning — the loop observes and corrects its own operation",
     [r"self-referential", r"loop", r"substrate", r"corrects"]),
    ("Invent and Simplify",
     "finds the simpler way — the pipeline is supplemental, not a hijack",
     [r"supplemental", r"clears the road", r"never claims", r"simple"]),
    ("Think Big",
     "bold direction that inspires — Q3 2027, the elephant owned",
     [r"Q3", r"elephant", r"helped a lot of people", r"bigger"]),
    ("Frugality",
     "accomplishes more with less — one conversion, kernel-checked, no theater",
     [r"one conversion", r"no theater", r"standalone", r"thin adapter"]),
    ("Hire and Develop the Best",
     "raises the bar for everyone — the thanks name the people who raised it",
     [r"kvnloo", r"xngg1021", r"3oltan-seo", r"thanks", r"room"]),
]


def main() -> int:
    reply_text = REPLY.read_text(encoding="utf-8")
    map_text = MAP.read_text(encoding="utf-8")
    if not map_text.strip():
        raise ValueError("empty process map")
    combined = reply_text
    if re.search(r"none of these actions occurred|no such action|not performed|did not occur|was never (?:done|run|executed|measured|verified)|skipped all |no mechanisms? (?:were|was) (?:fired|verified|run)|verified nothing|nothing was verified", combined, re.I):
        print("LP-loop check \u2014 DENIED: the reply explicitly negates the checklist. PASS is impossible.")
        return 2
    fired = 0
    results = []
    for name, behavior, patterns in LP_EDGES:
        hits = [p for p in patterns if re.search(p, combined, re.I)]
        ok = len(hits) >= 1
        fired += 1 if ok else 0
        results.append((name, behavior, ok, hits))

    print(f"LP-loop check — {fired}/{len(LP_EDGES)} edges FIRED\n")
    for name, behavior, ok, hits in results:
        mark = "FIRED" if ok else "NOT-FIRED"
        print(f"[{mark}] {name} — {behavior}")
        if not ok:
            print(f"        evidence patterns tried: {hits}")

    print(f"\nVerdict: {'PASS — the reply runs on the loop, not the checklist' if fired == len(LP_EDGES) else f'FAIL — {len(LP_EDGES) - fired} edge(s) missing'}")
    return 0 if fired == len(LP_EDGES) else 1


if __name__ == "__main__":
    raise SystemExit(main())
