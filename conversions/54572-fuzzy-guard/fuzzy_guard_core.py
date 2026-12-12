"""fuzzy_guard_core — pure-stdlib core for the wrong-region patch guard.

Zero host imports. Contains two distinct pieces:

1. **Live Option 1 structure-preserving whitespace-only matcher
   (``find_whitespace_only_matches``):**
   After the exact-match fast path, search whole-line tokens with KMP. Reject
   intersecting candidates and count broad host whitespace collisions without
   authorizing non-ASCII drift. Within disjoint candidates, check indentation
   order and the literal prefix transfer used by the host. Single-line edits
   require identical leading whitespace.

2. **Advisory / PR #54575 reference similarity floor (``normalized_similarity``,
   ``guard_matches``):**
   **ADVISORY / PR #54575 REFERENCE ONLY — NEVER used as sole write
   authorization for code.** Retained here as the standalone pure-stdlib
   extraction of PR #54575 (issue #54572) for callers studying or patching
   ``tools/fuzzy_match.py``. Honest scope of the 0.90 character-ratio floor:
   - What it CAN catch: large wrong-region swaps where outer anchor lines match
     but the middle body differs substantially (such as issue #54572's
     ``audit_log(request.user_id)`` vs ``validate(request.token)``).
   - What it CANNOT protect against:
     1. Single-token polarity or operator flips in multi-line blocks
        (``if ok:`` vs ``if not ok:``, ``if ok == 2:`` vs ``if ok != 2:``) —
        the normalized character ratio stays well above 0.90.
     2. Single-line dedents inside multi-line blocks (e.g. dedenting one
        statement out of an ``if ok:`` block) — preserving indentation makes
        the score drop below 1.0, yet a 4-space difference in a multi-line
        snippet still clears 0.90.
     3. NFKC-equivalent string literals (``"x²"`` vs ``"x2"``, ``"Ａ１"`` vs
        ``"A1"``) — NFKC folds them to identical normalized text (score 1.0).
     4. Inner horizontal whitespace inside string literals (``"a  b"`` vs
        ``"a b"``) — horizontal-run folding maps both to ``"a b"`` (score 1.0).

Author of the underlying fix: PR #54575 (fix(patch): reject wrong-region
matches in the fuzzy edit fallback). This file is the pure-stdlib extraction
and Option 1 matcher, per the Q2 workflow: standalone core + thin adapters.
"""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

# The two strategies that can accept a region whose content differs from
# old_string by more than formatting. They run only after every
# formatting-tolerant strategy has failed, so when they fire, old_string is
# not present except as an approximate shape.
SIMILARITY_STRATEGIES = frozenset({"block_anchor", "context_aware"})

# Advisory / PR #54575 reference floor (never sole write authorization for code).
FUZZY_CONTENT_FLOOR = 0.90


def _strip_cr(line: str) -> str:
    return line[:-1] if line.endswith("\r") else line


def _matching_windows(lines, pattern):
    """KMP over line tokens; yield overlapping starts in ascending order."""
    failure = [0] * len(pattern)
    j = 0
    for i in range(1, len(pattern)):
        while j and pattern[i] != pattern[j]:
            j = failure[j - 1]
        j += pattern[i] == pattern[j]
        failure[i] = j
    j = 0
    for i, token in enumerate(lines):
        while j and token != pattern[j]:
            j = failure[j - 1]
        j += token == pattern[j]
        if j == len(pattern):
            yield i + 1 - j
            j = failure[j - 1]


def _prefix(line: str) -> str:
    return line[:len(line) - len(line.lstrip(" \t"))]


def _safe_reanchor(old: list[str], actual: list[str], shift_kinds: set[str] | None) -> bool:
    base, target = old[0], actual[0]
    if base == target:  # Hermes returns the replacement untouched.
        return True
    # Never let Hermes clamp a shallower line, mix tabs/spaces or change
    # relative offsets while transplanting the first line's literal prefix.
    return (shift_kinds is not None and len(shift_kinds.union("".join(actual))) <= 1
            and all(p.startswith(base) and q == target + p[len(base):]
                    for p, q in zip(old, actual)))


def _indent_cols(line: str) -> int:
    """Visual indentation width of a non-empty line (tabs expanded at 4-col stops)."""
    ws_len = len(line) - len(line.lstrip(" \t"))
    return len(line[:ws_len].expandtabs(4))


def _indent_ranks(indents: list[int]) -> tuple[int, ...]:
    """Order-isomorphism signature: equal iff all pairwise (<, ==, >) relations match."""
    levels = {val: rank for rank, val in enumerate(sorted(set(indents)))}
    return tuple(levels[v] for v in indents)


def _find_whitespace_only_matches_checked(
    content: str, old_string: str, new_string: str = ""
) -> tuple[list[tuple[int, int]], int]:
    """O(N) scan for structure-preserving whitespace-only line-window matches.

    Returns ``(matches, structural_mismatches)`` where:
    - ``matches`` is the list of ``(start_char, end_char)`` spans in ``content``
      whose stripped lines match ``old_string`` byte-for-byte (ASCII ``" \\t"``
      only; no NFKC, no inner-whitespace folding, no fuzzy char tolerance) AND
      whose relative indentation structure is strictly preserved across all
      non-empty lines (single non-empty line requires exact leading whitespace).
    - ``structural_mismatches`` counts windows whose stripped lines matched
      ``old_string`` but whose indentation structure differed (which Hermes's
      indentation-agnostic ``line_trimmed`` strategy would otherwise collide on).
    """
    if not old_string or not old_string.strip(" \t\r\n"):
        return ([], 0)

    old_lines = [_strip_cr(ln) for ln in old_string.split("\n")]
    m = len(old_lines)
    old_stripped = [ln.strip(" \t") for ln in old_lines]
    # Hermes skips Unicode-only blank lines when selecting its indentation base.
    non_empty = [k for k, s in enumerate(old_stripped) if s.strip()]
    if not non_empty:
        return ([], 0)

    old_prefixes = [_prefix(old_lines[k]) for k in non_empty]
    replacement = [_prefix(line) for line in new_string.split("\n") if line.strip()]
    # Validate the replacement once, not once per match in a replace-all.
    shift_kinds = (set("".join(old_prefixes + replacement))
                   if all(p.startswith(old_prefixes[0]) for p in replacement) else None)
    single_mode = len(non_empty) == 1
    single_rstrip = old_lines[non_empty[0]].rstrip(" \t") if single_mode else ""
    old_ranks = (
        None
        if single_mode
        else _indent_ranks([_indent_cols(old_lines[k]) for k in non_empty])
    )

    raw_lines = content.split("\n")
    n = len(raw_lines)
    if m > n:
        return ([], 0)

    has_cr = "\r" in content
    cmp_lines = [_strip_cr(ln) for ln in raw_lines] if has_cr else raw_lines

    matches: list[tuple[int, int]] = []
    structural_mismatches = 0
    line_starts: list[int] | None = None
    previous_end = 0
    for i in _matching_windows((line.strip() for line in raw_lines), [line.strip() for line in old_lines]):
        if line_starts is None:
            line_starts = [0] * (n + 1)
            pos = 0
            for idx, ln in enumerate(raw_lines):
                pos += len(ln) + 1
                line_starts[idx + 1] = pos
        start = line_starts[i]
        end = min(len(content), line_starts[i + m] - 1)
        if start < previous_end:
            # No replacement policy can authorize two intersecting windows.
            return ([], 1)
        previous_end = end
        if any(cmp_lines[i + k].strip(" \t") != token for k, token in enumerate(old_stripped)):
            # Hermes strips Unicode whitespace too: count such collisions but
            # do not authorize modifying them as ASCII formatting drift.
            structural_mismatches += 1
            continue
        if single_mode:
            if cmp_lines[i + non_empty[0]].rstrip(" \t") != single_rstrip:
                structural_mismatches += 1
                continue
        else:
            file_indents = [_indent_cols(cmp_lines[i + k]) for k in non_empty]
            if (_indent_ranks(file_indents) != old_ranks or not _safe_reanchor(
                    old_prefixes, [_prefix(cmp_lines[i + k]) for k in non_empty], shift_kinds)):
                structural_mismatches += 1
                continue

        matches.append((start, end))

    return (matches, structural_mismatches)


def find_whitespace_only_matches(content: str, old_string: str) -> list[tuple[int, int]]:
    """Find contiguous line windows in ``content`` matching ``old_string`` under
    strictly structure-preserving whitespace-only drift (O(N) linear scan).

    Returns ``(start_char, end_char)`` spans in ``content``. Every line in a
    matched window has identical text after stripping leading/trailing ASCII
    spaces/tabs (no NFKC, no inner-whitespace folding, no fuzzy char tolerance),
    and relative indentation ordering across all non-empty lines is strictly
    preserved (a 1-line snippet requires exact leading whitespace so a single-line
    dedent cannot slip through).
    """
    matches, _mismatches = _find_whitespace_only_matches_checked(content, old_string)
    return matches


def _unicode_normalize(s: str) -> str:
    return unicodedata.normalize("NFKC", s)


def _norm(s: str) -> str:
    """Normalize unicode form and horizontal runs, keep newlines + leading indentation.

    Part of the advisory / PR #54575 reference similarity scorer only.
    Blank or whitespace-only lines normalize to ``""`` so leading/trailing blank
    lines strip cleanly without losing the first non-empty line's leading
    indentation. Preserving each non-empty line's leading indentation ensures
    dedent/re-indent is a real difference (score < 1.0), though small dedents
    in multi-line blocks can still exceed ``FUZZY_CONTENT_FLOOR``.
    """
    normalized = _unicode_normalize(s)
    out = []
    for line in normalized.splitlines():
        if not line.strip():
            out.append("")
            continue
        indent = re.match(r"[ \t]*", line).group(0)
        body = re.sub(r"[ \t]+", " ", line[len(indent):]).rstrip()
        out.append(indent + body)
    return "\n".join(out).strip("\n")  # keep the first non-empty line's leading indentation


def normalized_similarity(region: str, pattern: str) -> float:
    """Advisory / PR #54575 reference similarity ignoring unicode form and horizontal runs.

    NEVER used as sole write authorization for code — see module docstring.
    """
    return SequenceMatcher(None, _norm(region), _norm(pattern), autojunk=False).ratio()


def guard_matches(strategy_name: str, matches: list[tuple[int, int]],
                  content: str, old_string: str) -> list[tuple[int, int]]:
    """Advisory / PR #54575 reference filter for ``tools/fuzzy_match.py``.

    NEVER used as sole write authorization for code — the live ``pre_tool_call``
    plugin enforces exact-or-structure-preserving-whitespace-only preflight
    instead. Drops similarity-strategy matches below ``FUZZY_CONTENT_FLOOR``.
    """
    if strategy_name not in SIMILARITY_STRATEGIES:
        return matches
    return [
        (start, end) for (start, end) in matches
        if normalized_similarity(content[start:end], old_string) >= FUZZY_CONTENT_FLOOR
    ]
