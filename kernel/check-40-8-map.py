#!/usr/bin/env python3
"""F5 drift detector: fail closed unless the single canonical 40/8 source is
intact. Detects a seeded mutant (renamed group, re-slugged mechanism, drifted
count) before any checker posts claims from it."""
from __future__ import annotations
import sys as _sys
from pathlib import Path as _PL
_sys.path.insert(0, str(_PL(__file__).resolve().parent))
from map_40_8 import FAMILIES, FAMILY_COUNTS, NAME_GROUP, SLUG_NAME, family_of, mechanism_count

EXPECTED_COUNTS = {'spine': 10, 'schema and governance': 4, 'orchestration': 2,
                   'verification': 3, 'optional instruments': 4, 'capture pipeline': 1,
                   'generation': 1, 'applied holds': 15}

# slug->group distribution. Canonical rows and the measured reconciliation
# notes (m-fold/m-fidelity alias one pipeline row; VOI has no consumer slug):
# spine 9, schema-and-governance 4, orchestration 2, verification 3,
# optional instruments 4, capture pipeline 2 (twin), generation 1,
# applied holds 15. A re-aliased slug shifts this distribution.
EXPECTED_SLUG_COUNTS = {'spine': 9, 'schema and governance': 4, 'orchestration': 2,
                        'verification': 3, 'optional instruments': 4,
                        'capture pipeline': 2, 'generation': 1, 'applied holds': 15}

errors = []
if mechanism_count() != 40:
    errors.append(f"mechanism_count={mechanism_count()} != 40")
if set(FAMILIES) != set(EXPECTED_COUNTS):
    errors.append(f"families drifted: {set(FAMILIES) ^ set(EXPECTED_COUNTS)}")
for fam, n in EXPECTED_COUNTS.items():
    got = FAMILY_COUNTS.get(fam)
    if got != n:
        errors.append(f"{fam}: canonical row count {got} != {n}")
from collections import Counter as _C
import hashlib
import json
if hashlib.sha256(json.dumps(NAME_GROUP, sort_keys=True, separators=(",", ":")).encode()).hexdigest() != "95df845aae0653d046d78365478fd7ae17a435802a28cb8fdcfbbca84fa03f4d":
    errors.append("canonical mechanism membership changed")
actual_families = _C(NAME_GROUP.values())
if actual_families != EXPECTED_COUNTS:
    errors.append(f"named mechanism distribution differs: {actual_families}")
slug_counts = _C(family_of(s) for s in SLUG_NAME)
for fam, n in EXPECTED_SLUG_COUNTS.items():
    if slug_counts[fam] != n:
        errors.append(f"{fam}: slug distribution {slug_counts[fam]} != {n} (re-aliased?)")
# every slug resolves to a group, and its mechanism name is in the map
for slug, name in SLUG_NAME.items():
    if name not in NAME_GROUP:
        errors.append(f"{slug} -> unknown name {name!r}")
        continue
    if family_of(slug) != NAME_GROUP[name]:
        errors.append(f"{slug} group mismatch")

if errors:
    print("MAP DRIFT:", len(errors))
    for e in errors[:20]:
        print("  ", e)
    raise SystemExit(1)
print(f"map OK: 40 mechanisms in {len(FAMILIES)} families; groups "
      + ", ".join(f"{k}={v}" for k, v in sorted(FAMILY_COUNTS.items())))
