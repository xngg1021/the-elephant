"""kernel/40-8-map.py — SINGLE canonical 8-family source (ratified 2026-12-07).

Generated from c0wb0yp0tat0/mechanism-of-mechanisms@38967313e11f81580cc8a183b2cb2ec705d508d8:
docs/invention-kb-map.md (the 40/8 inventory) + mechanisms/CATALOG.md (statuses).
Every checker imports this one source; embedded family tables are deleted. Do not edit
by hand — regenerate from the canonical pair and ratify again.
"""
from __future__ import annotations

FAMILIES: tuple[str, ...] = ('spine', 'schema and governance', 'orchestration', 'verification', 'optional instruments', 'capture pipeline', 'generation', 'applied holds')
FAMILY_COUNTS: dict[str, int] = {'spine': 10, 'schema and governance': 4, 'orchestration': 2, 'verification': 3, 'optional instruments': 4, 'capture pipeline': 1, 'generation': 1, 'applied holds': 15}

NAME_GROUP: dict[str, str] = {
    '3-Prong Envelope': 'optional instruments',
    'A3 Problem-Solving': 'applied holds',
    'Base-Rate Sharpening / calibration-fold executor': 'spine',
    'Calibration Ledger': 'spine',
    'Consolidated Cadenced Event': 'verification',
    'Cynefin Context-Sensing Gate': 'schema and governance',
    'Cynefin Sense-Making': 'spine',
    'Deutero-Learning / Periodic Meta-Review': 'spine',
    'Double-Loop Escalation Gate': 'spine',
    'Failure-Type Triage': 'spine',
    'Harvest -> Refine -> Full-Fidelity Distill -> Fold -> Retokenize-on-Save': 'capture pipeline',
    'Improvement Kata': 'applied holds',
    'Lean Flow / JIT / Andon': 'applied holds',
    'Lean Startup': 'applied holds',
    'Mode-Frame Multi-Arm': 'generation',
    'Multi-Arm Cold-Held Synthesis': 'optional instruments',
    'OKRs': 'applied holds',
    'OODA Loop': 'applied holds',
    'Optionality Engineering': 'spine',
    'Poka-Yoke / mistake-proofing': 'applied holds',
    'Pre-Mortem': 'applied holds',
    'Psychological Safety': 'applied holds',
    "Red Team / Devil's Advocacy": 'spine',
    'Retrospective / Prime Directive': 'applied holds',
    'Rollback-Note Debt Ledger': 'schema and governance',
    'Run-Level Feedback Record': 'optional instruments',
    'SDCA / Standard Work / Hold-the-Gain': 'spine',
    'SRC Check S/T': 'verification',
    'Schema Envelope': 'schema and governance',
    'Schema-Primed Subagents + Disk Artifacts + Distilled Summaries': 'orchestration',
    'Senge Learning Organization': 'applied holds',
    'Specialized Orchestrator': 'orchestration',
    'Stack Composition Check': 'verification',
    'TWI Job Instruction': 'applied holds',
    'Team Mental Models': 'applied holds',
    'Theory of Constraints': 'applied holds',
    'Transactive Memory System': 'applied holds',
    'Two-Way Door': 'schema and governance',
    'Unaligned Discovery Probe': 'optional instruments',
    'Value of Information (VOI/EVPI/EVSI)': 'spine',
}

SLUG_NAME: dict[str, str] = {
    'm-3-prong': '3-Prong Envelope',
    'm-a3': 'A3 Problem-Solving',
    'm-base-rate': 'Base-Rate Sharpening / calibration-fold executor',
    'm-cadenced': 'Consolidated Cadenced Event',
    'm-calibration': 'Calibration Ledger',
    'm-composition': 'Stack Composition Check',
    'm-context-sensing': 'Cynefin Sense-Making',
    'm-cynefin': 'Cynefin Context-Sensing Gate',
    'm-dispatch': 'Schema-Primed Subagents + Disk Artifacts + Distilled Summaries',
    'm-double-loop': 'Double-Loop Escalation Gate',
    'm-failure-triage': 'Failure-Type Triage',
    'm-fidelity': 'Harvest -> Refine -> Full-Fidelity Distill -> Fold -> Retokenize-on-Save',
    'm-fold': 'Harvest -> Refine -> Full-Fidelity Distill -> Fold -> Retokenize-on-Save',
    'm-kata': 'Improvement Kata',
    'm-lean-flow': 'Lean Flow / JIT / Andon',
    'm-lean-startup': 'Lean Startup',
    'm-meta-review': 'Deutero-Learning / Periodic Meta-Review',
    'm-multi-arm': 'Mode-Frame Multi-Arm',
    'm-okrs': 'OKRs',
    'm-ooda': 'OODA Loop',
    'm-optionality': 'Optionality Engineering',
    'm-orchestrator': 'Specialized Orchestrator',
    'm-poka-yoke': 'Poka-Yoke / mistake-proofing',
    'm-pre-mortem': 'Pre-Mortem',
    'm-probe': 'Unaligned Discovery Probe',
    'm-psych-safety': 'Psychological Safety',
    'm-red-team': "Red Team / Devil's Advocacy",
    'm-retro': 'Retrospective / Prime Directive',
    'm-rollback-ledger': 'Rollback-Note Debt Ledger',
    'm-run-feedback': 'Run-Level Feedback Record',
    'm-schema-envelope': 'Schema Envelope',
    'm-senge': 'Senge Learning Organization',
    'm-src': 'SRC Check S/T',
    'm-standardize': 'SDCA / Standard Work / Hold-the-Gain',
    'm-synthesis': 'Multi-Arm Cold-Held Synthesis',
    'm-team-models': 'Team Mental Models',
    'm-toc': 'Theory of Constraints',
    'm-transactive': 'Transactive Memory System',
    'm-twi': 'TWI Job Instruction',
    'm-two-way-door': 'Two-Way Door',
}

def family_of(slug: str) -> str | None:
    name = SLUG_NAME.get(slug)
    return NAME_GROUP.get(name) if name else None

def family_of_name(name: str) -> str | None:
    return NAME_GROUP.get(name)

def name_group(name: str) -> str | None:
    """Canonical group for a mechanism label as checkers spell it (case/separator
    tolerant, unique kebab-prefix fallback). None means not canonical —
    callers must fail closed rather than guess."""
    import re as _re
    def fold(s: str) -> str:
        return _re.sub(r"[^a-z0-9]+", "", s.lower())
    def kk(s: str) -> str:
        return _re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    key = kk(name)
    if not key:
        return None
    folded = fold(name)
    for cn in NAME_GROUP:
        if fold(cn) == folded:
            return NAME_GROUP[cn]
    matches = [cn for cn in NAME_GROUP if kk(cn).startswith(key)]
    return NAME_GROUP[matches[0]] if len(matches) == 1 else None

def mechanism_count() -> int:
    return len(NAME_GROUP)

def strict_total(n: int | str) -> bool:
    """Fail closed: only the canonical 40/8 passes."""
    try:
        return int(n) == 40
    except (TypeError, ValueError):
        return False

# Measured reconciliation note (F5, ratified 2026-12-07): the checkers
# carry two consumer claims (m-fold, m-fidelity) for the single canonical
# pipeline row, and "Value of Information (VOI/EVPI/EVSI)" has no consumer
# claim yet. Not silently equalized: pipeline family counts will show 2
# claims against a canonical count of 1 until the checkers are reconciled.
RECONCILIATION_NOTE = {'pipeline_twin': ['m-fold', 'm-fidelity'], 'canonical_row': 'Harvest -> Refine -> Full-Fidelity Distill -> Fold -> Retokenize-on-Save', 'canonical_no_consumer_claim': 'Value of Information (VOI/EVPI/EVSI)'}
