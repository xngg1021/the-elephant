"""Historical advisory API. The policy-independent algorithms live in guard_matching.

Package and flat imports are supported. Historical replay tools also execute
this file by path, without putting the plugin directory on sys.path.
"""
from __future__ import annotations

if __package__:
    from . import guard_matching as _matching
else:
    # File-based callers need not add the plugin directory to global sys.path.
    from importlib.util import module_from_spec, spec_from_file_location
    from pathlib import Path

    _spec = spec_from_file_location("guard_matching", Path(__file__).with_name("guard_matching.py"))
    assert _spec is not None and _spec.loader is not None
    _matching = module_from_spec(_spec)
    _spec.loader.exec_module(_matching)

FUZZY_CONTENT_FLOOR = _matching.FUZZY_CONTENT_FLOOR
normalized_similarity = _matching.normalized_similarity
similar_matches = _matching.similar_matches
find_whitespace_only_matches = _matching.find_whitespace_only_matches
_find_whitespace_only_matches_checked = _matching._find_whitespace_only_matches_checked
_norm = _matching._norm

# Frozen vocabulary of the historical four-argument advisory API.
SIMILARITY_STRATEGIES = frozenset({"block_anchor", "context_aware"})


def guard_matches(strategy_name: str, matches: list[tuple[int, int]],
                  content: str, old_string: str) -> list[tuple[int, int]]:
    """Apply the historical advisory floor, never a live write authorization."""
    if strategy_name not in SIMILARITY_STRATEGIES:
        return matches
    return similar_matches(matches, content, old_string)
