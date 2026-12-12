"""Cold tests for fuzzy-guard (issue #54572, fix PR #54575).

Covers:
1. The standalone pure-stdlib core (`guard_matching.py`) extracted from
   PR #54575, including the exact `#54572` `audit_log` vs `validate` canary.
2. Indentation and blank-line preservation in `_norm()`, including leading
   whitespace-only lines.
3. Explicit counterexamples proving what the 0.90 character-ratio floor
   CANNOT catch (short polarity/operator flips, single-line dedents in
   multi-line blocks, NFKC-equivalent string literals, inner horizontal
   whitespace in string literals) — and proving that the live
   `pre_tool_call` preflight hook (`preflight_patch_call`) BLOCKS every
   single one of them when applied against a file containing the opposite
   version.
4. Package-relative imports (`__init__.py` -> `.hermes_adapter` ->
   `.guard_matching` and the `.fuzzy_guard_core` legacy facade) without relying on flat
   `sys.path` imports.
"""
from __future__ import annotations

import ast
import importlib.util
import logging
import sys
import time
from pathlib import Path
from typing import Any

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent


def _load_plugin_package(pkg_name: str = "fuzzy_guard_cold_pkg"):
    """Load the plugin directory as a real package (mirroring Hermes's loader)."""
    for key in list(sys.modules):
        if key == pkg_name or key.startswith(f"{pkg_name}."):
            del sys.modules[key]
    spec = importlib.util.spec_from_file_location(
        pkg_name,
        PLUGIN_DIR / "__init__.py",
        submodule_search_locations=[str(PLUGIN_DIR)],
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[pkg_name] = module
    spec.loader.exec_module(module)
    return module


_PKG = _load_plugin_package()
_CORE = sys.modules[f"{_PKG.__name__}.guard_matching"]
_LEGACY = sys.modules[f"{_PKG.__name__}.fuzzy_guard_core"]
_ADAPTER = sys.modules[f"{_PKG.__name__}.hermes_adapter"]

FUZZY_CONTENT_FLOOR = _CORE.FUZZY_CONTENT_FLOOR
_norm = _CORE._norm
find_whitespace_only_matches = _CORE.find_whitespace_only_matches
guard_matches = _LEGACY.guard_matches
normalized_similarity = _CORE.normalized_similarity
_reset_passthrough_log_state = _ADAPTER._reset_passthrough_log_state
apply_guard = _ADAPTER.apply_guard
preflight_patch_call = _ADAPTER.preflight_patch_call
on_pre_tool_call = _PKG.on_pre_tool_call


WRONG_REGION_CONTENT = (
    "def handler(request):\n"
    "    audit_log(request.user_id)\n"
    "    return process(request)\n"
)

WRONG_REGION_OLD = (
    "def handler(request):\n"
    "    validate(request.token)\n"
    "    return process(request)"
)


# --- Package loading & strict relative imports ---


def test_package_loads_with_strict_relative_imports_without_sys_path(monkeypatch):
    """Loading as a package works with PLUGIN_DIR absent from sys.path and no flat modules."""
    plugin_strs = {str(PLUGIN_DIR), str(PLUGIN_DIR.resolve())}
    clean_path = [p for p in sys.path if p not in plugin_strs]
    monkeypatch.setattr(sys, "path", clean_path)
    for flat_name in ("fuzzy_guard_core", "hermes_adapter"):
        monkeypatch.delitem(sys.modules, flat_name, raising=False)

    assert str(PLUGIN_DIR) not in sys.path
    assert str(PLUGIN_DIR.resolve()) not in sys.path

    pkg_name = "fuzzy_guard_isolated_relimport_pkg"
    try:
        pkg = _load_plugin_package(pkg_name)
        assert callable(pkg.register)
        assert callable(pkg.on_pre_tool_call)
        assert callable(pkg.preflight_patch_call)
        assert callable(pkg.apply_guard)
        assert "fuzzy_guard_core" not in sys.modules
        assert "hermes_adapter" not in sys.modules
    finally:
        for key in list(sys.modules):
            if key == pkg_name or key.startswith(f"{pkg_name}."):
                sys.modules.pop(key, None)


# --- Standalone PR #54575 core (fuzzy_guard_core) ---


def test_wrong_region_block_anchor_rejected():
    # Simulate block_anchor having matched the whole block (first/last lines
    # shared, middle different) — the exact #54572 bug scenario.
    matches = [(0, len(WRONG_REGION_CONTENT))]
    survivors = guard_matches("block_anchor", matches, WRONG_REGION_CONTENT, WRONG_REGION_OLD)
    assert survivors == [], f"wrong-region match survived: {survivors}"
    assert apply_guard("block_anchor", matches, WRONG_REGION_CONTENT, WRONG_REGION_OLD) == []


def test_wrong_region_context_aware_rejected():
    matches = [(0, len(WRONG_REGION_CONTENT))]
    survivors = guard_matches("context_aware", matches, WRONG_REGION_CONTENT, WRONG_REGION_OLD)
    assert survivors == [], f"wrong-region match survived: {survivors}"


def test_legitimate_whitespace_drift_still_passes_core():
    # Same text, only indentation drifted — survives the PR #54575 core floor.
    content = "def foo():\n    x = 1\n    y = 2\n    return x + y\n"
    old = "def foo():\n  x = 1\n  y = 2\n  return x + y"
    matches = [(0, len(content))]
    survivors = guard_matches("block_anchor", matches, content, old)
    assert len(survivors) == 1, f"legitimate drift rejected: {survivors}"


def test_unicode_form_drift_still_passes_core():
    # NFKC normalization: full-width vs half-width passes the PR #54575 core floor.
    content = "def f():\n    return 'ＡＢＣ'\n"
    old = "def f():\n    return 'ABC'"
    matches = [(0, len(content))]
    survivors = guard_matches("context_aware", matches, content, old)
    assert len(survivors) == 1, f"unicode drift rejected: {survivors}"


def test_non_similarity_strategy_untouched():
    # Exact-match strategies must not be filtered at all.
    matches = [(0, 10)]
    survivors = guard_matches("exact", matches, "x" * 10, "y" * 10)
    assert survivors == matches


def test_core_does_not_choose_host_strategies():
    # Check local imports inside functions too, before any particular path is called.
    tree = ast.parse((PLUGIN_DIR / "guard_matching.py").read_bytes())
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert node.level == 0 and node.module is not None
            assert node.module.split(".")[0] in sys.stdlib_module_names
        elif isinstance(node, ast.Import):
            assert all(alias.name.split(".")[0] in sys.stdlib_module_names for alias in node.names)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            assert node.value not in {"block_anchor", "context_aware"}
    assert not hasattr(_CORE, "SIMILARITY_STRATEGIES")
    assert _CORE.similar_matches([(0, 2)], "ab", "xy") == []


@pytest.mark.parametrize("strategy,filtered", [
    ("block_anchor", True), ("context_aware", True), ("exact", False), ("unknown", False),
])
def test_legacy_guard_and_adapter(monkeypatch, strategy, filtered):
    # A standalone caller imports these names without initializing the plugin.
    monkeypatch.syspath_prepend(str(PLUGIN_DIR))
    monkeypatch.delitem(sys.modules, "fuzzy_guard_core", raising=False)
    from fuzzy_guard_core import SIMILARITY_STRATEGIES, guard_matches

    assert isinstance(SIMILARITY_STRATEGIES, frozenset)
    assert SIMILARITY_STRATEGIES == {"block_anchor", "context_aware"}
    assert (strategy in SIMILARITY_STRATEGIES) is filtered
    matches = [(0, 4), (4, 8)]
    for guard in (guard_matches, apply_guard):
        result = guard(strategy_name=strategy, matches=matches, content="samezzzz", old_string="same")
        if filtered:
            assert result == [(0, 4)]
        else:
            assert result is matches


def test_legacy_import_by_filename_without_plugin_on_sys_path(monkeypatch):
    monkeypatch.setattr(sys, "path", [p for p in sys.path if p != str(PLUGIN_DIR)])
    monkeypatch.delitem(sys.modules, "guard_matching", raising=False)
    spec = importlib.util.spec_from_file_location("legacy_guard", PLUGIN_DIR / "fuzzy_guard_core.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.guard_matches("block_anchor", [(0, 2)], "ab", "xy") == []


def test_similarity_floor_value():
    assert 0.0 <= normalized_similarity("a", "b") < FUZZY_CONTENT_FLOOR
    assert normalized_similarity("same text here", "same text here") >= FUZZY_CONTENT_FLOOR


def test_autojunk_off_long_similar_strings():
    a = "x" + "a" * 1000
    b = "y" + "a" * 1000
    score = normalized_similarity(a, b)
    assert score > 0.99  # used to score 0.0 via autojunk on 1000-char runs


# --- Leading indentation + blank-line regressions ---


def test_first_line_indentation_preserved_across_blank_lines():
    """Leading blank lines (empty or whitespace-only) strip without losing first-line indent."""
    with_empty_blank = "\n    tick()\nreset()\n\n"
    with_ws_blank = "   \n    tick()\nreset()\n  \n"
    unindented = "tick()\nreset()"

    assert _norm(with_empty_blank) == "    tick()\nreset()"
    assert _norm(with_ws_blank) == "    tick()\nreset()"
    assert _norm(with_ws_blank) == _norm(with_empty_blank)
    assert normalized_similarity(with_empty_blank, unindented) < 1.0
    assert normalized_similarity(with_ws_blank, unindented) < 1.0


# --- Honest counterexamples: limits of the 0.90 char-ratio floor vs preflight hook ---


SIX_LINE_IF_OK = (
    "def handle(ok, item):\n"
    "    if ok:\n"
    "        audit_event(item)\n"
    "        commit_item(item)\n"
    "        notify_user(item)\n"
    "        return True\n"
)

SIX_LINE_IF_NOT_OK = SIX_LINE_IF_OK.replace("if ok:", "if not ok:")

SIX_LINE_EQ_2 = (
    "def handle(ok, item):\n"
    "    if ok == 2:\n"
    "        audit_event(item)\n"
    "        commit_item(item)\n"
    "        notify_user(item)\n"
    "        return True\n"
)

SIX_LINE_NE_2 = SIX_LINE_EQ_2.replace("if ok == 2:", "if ok != 2:")

DEDENT_IN_BLOCK = "if ok:\n    log()\n    transfer()\n"
DEDENT_OUT_OF_BLOCK = "if ok:\n    log()\ntransfer()\n"

NFKC_SUPERSCRIPT_FILE = 'LABEL = "x²"\n'
NFKC_SUPERSCRIPT_OLD = 'LABEL = "x2"\n'

NFKC_FULLWIDTH_FILE = 'CODE = "Ａ１"\n'
NFKC_FULLWIDTH_OLD = 'CODE = "A1"\n'

LITERAL_SPACE_FILE = 'MSG = "a  b"\n'
LITERAL_SPACE_OLD = 'MSG = "a b"\n'


def test_counterexample_polarity_flip_clears_char_ratio_floor():
    """Documented limit: `if ok:` vs `if not ok:` in a 6-line block clears 0.90."""
    score = normalized_similarity(SIX_LINE_IF_OK, SIX_LINE_IF_NOT_OK)
    assert score >= FUZZY_CONTENT_FLOOR
    matches = [(0, len(SIX_LINE_IF_OK))]
    assert guard_matches("block_anchor", matches, SIX_LINE_IF_OK, SIX_LINE_IF_NOT_OK) == matches


def test_counterexample_operator_flip_clears_char_ratio_floor():
    """Documented limit: `if ok == 2:` vs `if ok != 2:` in a 6-line block clears 0.90."""
    score = normalized_similarity(SIX_LINE_EQ_2, SIX_LINE_NE_2)
    assert score >= FUZZY_CONTENT_FLOOR
    matches = [(0, len(SIX_LINE_EQ_2))]
    assert guard_matches("block_anchor", matches, SIX_LINE_EQ_2, SIX_LINE_NE_2) == matches


def test_counterexample_inner_dedent_below_one_but_clears_floor():
    """Documented limit: single-line dedent scores < 1.0, yet still clears 0.90."""
    score = normalized_similarity(DEDENT_IN_BLOCK, DEDENT_OUT_OF_BLOCK)
    assert score < 1.0
    assert score >= FUZZY_CONTENT_FLOOR
    matches = [(0, len(DEDENT_IN_BLOCK))]
    assert guard_matches("block_anchor", matches, DEDENT_IN_BLOCK, DEDENT_OUT_OF_BLOCK) == matches


def test_counterexample_nfkc_string_literals_conflated_to_one():
    """Documented limit: NFKC conflates distinct string literals to score 1.0."""
    assert normalized_similarity('"x²"', '"x2"') == 1.0
    assert normalized_similarity('"Ａ１"', '"A1"') == 1.0


def test_counterexample_string_literal_inner_whitespace_conflated_to_one():
    """Documented limit: horizontal-space folding conflates `"a  b"` and `"a b"` to 1.0."""
    assert normalized_similarity('"a  b"', '"a b"') == 1.0


@pytest.mark.parametrize(
    "name,file_content,old_string",
    [
        ("first-line-indent-empty-blank", "tick()\nreset()\n", "\n    tick()\nreset()\n\n"),
        ("first-line-indent-ws-blank", "tick()\nreset()\n", "   \n    tick()\nreset()\n  \n"),
        ("first-line-indent-two-line", "tick()\nreset()\n", "    tick()\nreset()\n"),
        ("single-line-indent-mismatch", "tick()\n", "    tick()"),
        ("single-line-tab-vs-space", "    tick()\n", "\ttick()"),
        ("first-line-indent-in-block", "if ok:\n    tick()\nreset()\n", "if ok:\ntick()\nreset()\n"),
        ("polarity-flip-if-ok", SIX_LINE_IF_OK, SIX_LINE_IF_NOT_OK),
        ("operator-flip-eq-ne", SIX_LINE_EQ_2, SIX_LINE_NE_2),
        ("inner-block-dedent", DEDENT_IN_BLOCK, DEDENT_OUT_OF_BLOCK),
        ("nfkc-superscript", NFKC_SUPERSCRIPT_FILE, NFKC_SUPERSCRIPT_OLD),
        ("nfkc-fullwidth", NFKC_FULLWIDTH_FILE, NFKC_FULLWIDTH_OLD),
        ("literal-inner-space", LITERAL_SPACE_FILE, LITERAL_SPACE_OLD),
        ("issue-54572-wrong-region", WRONG_REGION_CONTENT, WRONG_REGION_OLD),
    ],
)
def test_preflight_blocks_every_counterexample(tmp_path, name, file_content, old_string):
    """The live pre_tool_call preflight blocks EVERY counterexample above."""
    target = tmp_path / f"{name}.py"
    target.write_text(file_content, encoding="utf-8")

    directive = preflight_patch_call(
        "patch",
        {"path": str(target), "old_string": old_string, "new_string": "# replaced\n"},
    )
    assert isinstance(directive, dict), f"{name}: expected block directive, got {directive!r}"
    assert directive.get("action") == "block"
    assert isinstance(directive.get("message"), str) and directive["message"]
    assert "[fuzzy-guard]" in directive["message"]
    assert "no exact or structure-preserving whitespace-only match" in directive["message"]
    # Also verify __init__.on_pre_tool_call routes identically.
    assert on_pre_tool_call(
        tool_name="patch",
        args={"path": str(target), "old_string": old_string, "new_string": "# replaced\n"},
    ) == directive


# --- Option 1 structure-preserving whitespace-only matching ---


@pytest.mark.parametrize(
    "name,file_content,old_string",
    [
        (
            "global-4-to-2-reindent",
            "def foo():\n    x = 1\n    y = 2\n    return x + y\n",
            "def foo():\n  x = 1\n  y = 2\n  return x + y",
        ),
        (
            "uniform-indent-shift",
            "class C:\n    def foo():\n        x = 1\n        y = 2\n",
            "def foo():\n    x = 1\n    y = 2",
        ),
        (
            "multi-level-4-to-2-reindent",
            "if a:\n    if b:\n        do_x()\n    do_y()\n",
            "if a:\n  if b:\n    do_x()\n  do_y()",
        ),
        (
            "tabs-vs-spaces-preserving-nesting",
            "def f():\n    if ok:\n        return 1\n",
            "def f():\n\tif ok:\n\t\treturn 1",
        ),
        (
            "single-line-trailing-ws-and-crlf",
            "if ok:\r\n    tick()   \r\n",
            "    tick()",
        ),
    ],
)
def test_preflight_allows_structure_preserving_whitespace_only_drift(
    tmp_path, name, file_content, old_string
):
    """Unique structure-preserving whitespace-only drift is allowed (Option 1)."""
    target = tmp_path / f"{name}.py"
    target.write_bytes(file_content.encode("utf-8"))

    matches = find_whitespace_only_matches(file_content, old_string)
    assert len(matches) == 1, f"{name}: expected 1 whitespace-only match, got {matches}"

    assert preflight_patch_call(
        "patch",
        {"path": str(target), "old_string": old_string, "new_string": "# updated\n"},
    ) is None


def test_find_whitespace_only_matches_rejects_single_line_indent_change():
    """find_whitespace_only_matches requires exact leading whitespace for 1-line snippets."""
    assert find_whitespace_only_matches("    tick()\n", "tick()") == []
    assert find_whitespace_only_matches("tick()\n", "    tick()") == []
    assert find_whitespace_only_matches("    tick()\n", "  tick()") == []
    assert find_whitespace_only_matches("    tick()\n", "\ttick()") == []
    assert len(find_whitespace_only_matches("    tick()   \r\n", "    tick()")) == 1


def test_preflight_whitespace_only_ambiguous_and_replace_all(tmp_path):
    target = tmp_path / "dup_ws.py"
    target.write_text(
        "def a():\n    x = 1\n    return x\n\n"
        "def a():\n    x = 1\n    return x\n",
        encoding="utf-8",
    )
    old_ws = "def a():\n  x = 1\n  return x"
    assert len(find_whitespace_only_matches(target.read_text(encoding="utf-8"), old_ws)) == 2

    blocked = preflight_patch_call(
        "patch",
        {"path": str(target), "old_string": old_ws, "new_string": "pass", "replace_all": False},
    )
    assert isinstance(blocked, dict) and blocked["action"] == "block"
    assert "matched 2 whitespace-only locations" in blocked["message"]

    allowed = preflight_patch_call(
        "patch",
        {"path": str(target), "old_string": old_ws, "new_string": "pass", "replace_all": True},
    )
    assert allowed is None


def test_preflight_blocks_whitespace_drift_when_structurally_different_copy_exists(tmp_path):
    """If another region shares stripped lines with different indentation, force exact match."""
    target = tmp_path / "mixed_indent.py"
    target.write_text(
        "if ok:\n    log()\n    transfer()\n\n"
        "if ok:\n    log()\ntransfer()\n",
        encoding="utf-8",
    )
    old_ws = "if ok:\n  log()\n  transfer()"
    blocked = preflight_patch_call(
        "patch",
        {"path": str(target), "old_string": old_ws, "new_string": "pass", "replace_all": True},
    )
    assert isinstance(blocked, dict) and blocked["action"] == "block"
    assert "differing indentation structure" in blocked["message"]


@pytest.mark.parametrize("file_text,old,new", [
    ("        x\n    y\n", "    x\ny", "    X\nY"),
    ("\talpha\n\t\tbeta\n", "    alpha\n        beta", "    A\n        B"),
    ("        alpha\n            beta\n", "    alpha\n        beta", "    A\nB"),
])
def test_fg02_literal_reanchor(tmp_path, file_text, old, new):
    target = tmp_path / "indent.txt"
    target.write_bytes(file_text.encode())
    result = preflight_patch_call("patch", {"path": str(target), "old_string": old, "new_string": new})
    assert result and result["action"] == "block"


def test_fg03_replace_all_disjoint(tmp_path):
    path = tmp_path / "items"
    args = {"path": str(path), "old_string": "a\na", "new_string": "item", "replace_all": True}
    path.write_bytes(b"  a\n  a\n  a\n")
    result = preflight_patch_call("patch", args)
    assert result and result["action"] == "block"
    path.write_bytes(b"  a\n  a\n-\n  a\n  a\n")
    assert preflight_patch_call("patch", args) is None


def test_fg03_replacement_prefixes_checked_once(monkeypatch):
    checks = 0
    prefix = _CORE._prefix

    class ReplacementPrefix(str):
        def startswith(self, *args):
            nonlocal checks
            checks += 1
            return super().startswith(*args)

    monkeypatch.setattr(_CORE, "_prefix", lambda line: (
        ReplacementPrefix(prefix(line)) if line.endswith("new") else prefix(line)))
    matches, collisions = _CORE._find_whitespace_only_matches_checked(
        "    a\n      b\n" * 32, "  a\n    b", "  new\n" * 64)
    assert len(matches) == 32 and not collisions
    assert checks <= 64


def test_fg03_shared_empty_boundary_is_disjoint(tmp_path):
    content = "\n  a \n\n  a \n"
    old = "\n  a\n"
    assert find_whitespace_only_matches(content, old) == [(0, 6), (6, 12)]
    path = tmp_path / "items"
    path.write_bytes(content.encode())
    assert preflight_patch_call("patch", {"path": str(path), "old_string": old,
                                         "new_string": "item", "replace_all": True}) is None


@pytest.mark.parametrize("body", [
    "*** Begin Patch\n*** Add File: new.txt\n+ok\n*** End Patch\n*** Update File: example.txt",
    "*** Update File: ignored.txt\r\n***  Begin Patch\r\n*** Add File: new.txt\r\n+ok\r\n*** End Patch",
])
def test_fg04_v4a_ignores_updates_outside_patch(body):
    assert preflight_patch_call("patch", {"patch": body}) is None


@pytest.mark.parametrize("m", [128, 512])
def test_fg03_repeated_anchor_scaling(m):
    # Count line comparisons rather than clock ticks on the repeated-prefix miss.
    comparisons = 0

    class Token(str):
        def __eq__(self, other):
            nonlocal comparisons
            comparisons += 1
            return super().__eq__(other)

        def __ne__(self, other):
            return not self == other

    lines = [Token("a") for _ in range(4000)]
    pattern = [Token("a") for _ in range(m - 1)] + [Token("b")]
    assert list(_CORE._matching_windows(lines, pattern)) == []
    assert 0 < comparisons <= 4 * (len(lines) + m)


@pytest.mark.parametrize("data,old,allowed", [
    (b"\xef\xbb\xbfentry   \r\nend\r\n", "entry\nend", True),
    (b"\xff\nentry\n", "absent", False),
    (b"one\r\n  two\r\none\ntwo\n", "one\n  two", False),
    (b"one\rtwo\n", "one\ntwo", False),
    (b"alpha \nbeta\nnext\n", "alpha\nbeta\n", False),
])
def test_fg04_matching_view(tmp_path, data, old, allowed):
    path = tmp_path / "sample"
    path.write_bytes(data)
    result = preflight_patch_call("patch", {"path": str(path), "old_string": old, "new_string": "new"})
    assert (result is None) == allowed


@pytest.mark.parametrize("mode,blocked", [(None, False), ("patch", True), ("replace", True)])
def test_fg04_mixed_shape(tmp_path, mode, blocked):
    path = tmp_path / "sample"
    path.write_text("present")
    args = {"path": str(path), "patch": "*** Update File: demo\n-old\n+new", "old_string": "absent",
            "new_string": "new", "mode": mode}
    result = preflight_patch_call("patch", args)
    assert (result is not None and result["action"] == "block") == blocked


# --- preflight_patch_call contract tests ---


@pytest.mark.parametrize("eol", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_preflight_allows_exact_unique_match(tmp_path, eol):
    target = tmp_path / "ok.py"
    target.write_bytes(WRONG_REGION_CONTENT.replace("\n", eol).encode("utf-8"))
    assert preflight_patch_call(
        "patch",
        {
            "path": str(target),
            "old_string": "    audit_log(request.user_id)" + eol,
            "new_string": "    audit_log(request.user_id, strict=True)" + eol,
        },
    ) is None


def test_preflight_blocks_ambiguous_match_unless_replace_all(tmp_path):
    target = tmp_path / "dup.py"
    target.write_text("x = 1\ny = 2\nx = 1\n", encoding="utf-8")

    blocked = preflight_patch_call(
        "patch",
        {"path": str(target), "old_string": "x = 1", "new_string": "x = 2", "replace_all": False},
    )
    assert blocked is not None
    assert blocked["action"] == "block"
    assert "matched 2 locations" in blocked["message"]

    allowed = preflight_patch_call(
        "patch",
        {"path": str(target), "old_string": "x = 1", "new_string": "x = 2", "replace_all": True},
    )
    assert allowed is None


def test_preflight_passes_through_v4a_non_patch_and_unreadable(tmp_path):
    assert preflight_patch_call("read_file", {"path": str(tmp_path / "x.py")}) is None
    assert preflight_patch_call("patch", None) is None
    assert preflight_patch_call(
        "patch",
        {"patch": "*** Begin Patch\n*** Update File: a.py\n@@\n-a\n+b\n*** End Patch\n"},
    )["action"] == "block"
    # Missing file -> pass through so Hermes's patch tool emits its native file error.
    assert preflight_patch_call(
        "patch",
        {"path": str(tmp_path / "missing.py"), "old_string": "a", "new_string": "b"},
    ) is None
    # Directory -> pass through.
    assert preflight_patch_call(
        "patch",
        {"path": str(tmp_path), "old_string": "a", "new_string": "b"},
    ) is None
    # Undecodable bytes survive matching; an absent anchor is still blocked.
    bad_utf8 = tmp_path / "binary.bin"
    bad_utf8.write_bytes(b"\xff\xfe\x00\x80")
    assert preflight_patch_call(
        "patch",
        {"path": str(bad_utf8), "old_string": "a", "new_string": "b"},
    )["action"] == "block"


# --- Log-once pass-through verification ---


def test_passthrough_logs_once_per_reason(tmp_path, caplog):
    """V4A, unknown shape, and unreadable file pass through and log exactly once each."""
    _reset_passthrough_log_state()
    v4a = {"patch": "*** Begin Patch\n*** Add File: a.py\n+b\n*** End Patch\n"}
    missing = {"path": str(tmp_path / "does_not_exist.py"), "old_string": "a", "new_string": "b"}

    with caplog.at_level(logging.INFO, logger=_ADAPTER.logger.name):
        # Non-patch tool is silent (0 logs).
        assert preflight_patch_call("read_file", {"path": str(tmp_path / "x.py")}) is None
        assert caplog.records == []

        # V4A called twice -> returns None both times, logs exactly once.
        assert preflight_patch_call("patch", v4a) is None
        assert preflight_patch_call("patch", v4a) is None
        v4a_logs = [r for r in caplog.records if "(v4a_patch)" in r.getMessage()]
        assert len(v4a_logs) == 1

        # Unknown / incomplete shape called twice -> returns None both times, logs exactly once.
        assert preflight_patch_call("patch", {"path": str(tmp_path / "a.py")}) is None
        assert preflight_patch_call("patch", None) is None
        unknown_logs = [r for r in caplog.records if "(unknown_shape)" in r.getMessage()]
        assert len(unknown_logs) == 1

        # Unreadable / missing file called twice -> returns None both times, logs exactly once.
        assert preflight_patch_call("patch", missing) is None
        assert preflight_patch_call("patch", missing) is None
        unreadable_logs = [r for r in caplog.records if "(unreadable_file)" in r.getMessage()]
        assert len(unreadable_logs) == 1

        assert len(caplog.records) == 3


# --- Explicit hook_contract tests (pytest -k hook_contract) ---


def _assert_valid_pre_tool_call_return(result: Any) -> None:
    """Hermes pre_tool_call hook contract validator."""
    if result is None:
        return
    assert isinstance(result, dict), f"non-None hook return must be dict, got {type(result).__name__}"
    action = result.get("action")
    assert action in {"block", "approve", "modify"}, (
        f"invalid pre_tool_call action {action!r} in {result!r}"
    )
    if action == "block":
        msg = result.get("message")
        assert isinstance(msg, str) and bool(msg.strip()), (
            f"block directive requires non-empty string message, got {msg!r}"
        )
    elif action == "modify":
        mod_args = result.get("args")
        assert isinstance(mod_args, dict) and bool(mod_args), (
            f"modify directive requires non-empty dict args, got {mod_args!r}"
        )


def test_hook_contract_all_call_shapes(tmp_path):
    """Every non-None return from on_pre_tool_call conforms to Hermes's directive contract."""
    target = tmp_path / "sample.py"
    target.write_text(
        "def foo():\n    x = 1\n    y = 2\n    return x + y\n\nDUP = 1\nDUP = 1\n",
        encoding="utf-8",
    )
    bad_utf8 = tmp_path / "bad.bin"
    bad_utf8.write_bytes(b"\xff\xfe\x00")

    cases = [
        ("read_file", {"path": str(target)}),
        ("patch", None),
        ("patch", {"path": str(target)}),
        ("patch", {"patch": "*** Begin Patch\n*** Update File: a.py\n@@\n-a\n+b\n*** End Patch\n"}),
        ("patch", {"path": str(tmp_path / "missing.py"), "old_string": "a", "new_string": "b"}),
        ("patch", {"path": str(bad_utf8), "old_string": "a", "new_string": "b"}),
        ("patch", {"path": str(target), "old_string": "    x = 1\n", "new_string": "    x = 2\n"}),
        (
            "patch",
            {
                "path": str(target),
                "old_string": "def foo():\n  x = 1\n  y = 2\n  return x + y",
                "new_string": "def foo():\n    return 3",
            },
        ),
        (
            "patch",
            {
                "path": str(target),
                "old_string": "def foo():\n    x = 999\n    y = 2\n    return x + y",
                "new_string": "# nope",
            },
        ),
        (
            "patch",
            {
                "path": str(target),
                "old_string": "def foo():\n    x = 1\ny = 2\n    return x + y",
                "new_string": "# dedent",
            },
        ),
        ("patch", {"path": str(target), "old_string": "DUP = 1", "new_string": "DUP = 2"}),
        (
            "patch",
            {"path": str(target), "old_string": "DUP = 1", "new_string": "DUP = 2", "replace_all": True},
        ),
    ]

    saw_block = False
    saw_none = False
    for tool_name, args in cases:
        result = on_pre_tool_call(tool_name=tool_name, args=args)
        _assert_valid_pre_tool_call_return(result)
        if result is None:
            saw_none = True
        elif result.get("action") == "block":
            saw_block = True

    assert saw_block and saw_none


def test_hook_contract_validator_rejects_legacy_matches_dict():
    """Contract validator explicitly rejects the legacy {**args, 'matches': []} dict."""
    legacy_bad = {
        "path": "foo.py",
        "old_string": "a",
        "new_string": "b",
        "matches": [],
    }
    with pytest.raises(AssertionError):
        _assert_valid_pre_tool_call_return(legacy_bad)
    with pytest.raises(AssertionError):
        _assert_valid_pre_tool_call_return({"action": "block", "message": ""})
    with pytest.raises(AssertionError):
        _assert_valid_pre_tool_call_return({"action": "block", "message": "   "})
    with pytest.raises(AssertionError):
        _assert_valid_pre_tool_call_return({"action": "unknown", "message": "x"})


# --- 10 MB file timeout safety ---


def test_preflight_10mb_file_timeout_safety(tmp_path):
    """10 MB file preflight completes well under 2.0s (Hermes pre_tool_call timeout is 30s)."""
    line = "    value_item_12345 = compute_something(arg_a, arg_b)\n"
    tail = "def unique_tail_anchor():\n    result = 1\n    return result\n"
    repeat_count = (10 * 1024 * 1024 // len(line)) + 1
    big_content = (line * repeat_count) + tail
    assert len(big_content.encode("utf-8")) >= 10 * 1024 * 1024

    big_file = tmp_path / "big_10mb.py"
    big_file.write_bytes(big_content.encode("utf-8"))
    assert big_file.read_bytes().endswith(tail.encode("utf-8"))

    # 1. Exact match near end of file -> allowed fast.
    t0 = time.perf_counter()
    res_exact = on_pre_tool_call(
        tool_name="patch",
        args={"path": str(big_file), "old_string": tail, "new_string": "# updated\n"},
    )
    elapsed_exact = time.perf_counter() - t0
    assert res_exact is None
    assert elapsed_exact < 2.0, f"10 MB exact preflight took {elapsed_exact:.3f}s"

    # 2. Structure-preserving whitespace-only match near end -> allowed fast.
    t0 = time.perf_counter()
    res_ws = on_pre_tool_call(
        tool_name="patch",
        args={
            "path": str(big_file),
            "old_string": "def unique_tail_anchor():\n  result = 1\n  return result",
            "new_string": "# updated\n",
        },
    )
    elapsed_ws = time.perf_counter() - t0
    assert res_ws is None
    assert elapsed_ws < 2.0, f"10 MB whitespace-only preflight took {elapsed_ws:.3f}s"

    # 3. Worst-case non-match (anchor matches every line in 10 MB file, 2nd line misses) -> blocked fast.
    t0 = time.perf_counter()
    res_miss = on_pre_tool_call(
        tool_name="patch",
        args={
            "path": str(big_file),
            "old_string": "  value_item_12345 = compute_something(arg_a, arg_b)\n  never_present_line()",
            "new_string": "# nope\n",
        },
    )
    elapsed_miss = time.perf_counter() - t0
    assert isinstance(res_miss, dict) and res_miss.get("action") == "block"
    assert elapsed_miss < 2.0, f"10 MB worst-case non-match preflight took {elapsed_miss:.3f}s"


def test_preflight_does_not_treat_lf_old_string_as_exact_match_on_crlf_file(tmp_path):
    """CRLF files must be read without universal-newline translation so LF old_string cannot bypass preflight."""
    crlf_file = tmp_path / "win.py"
    crlf_file.write_bytes(b"def f():\r\n    x = 1\r\n    return x\r\n")
    # If universal newlines were enabled, content.count("def f():\n    x = 1\n    return x\n") would be 1.
    # With raw CRLF preserved, exact count is 0; structurally mismatched indentation is then blocked.
    res = preflight_patch_call(
        "patch",
        {
            "path": str(crlf_file),
            "old_string": "def f():\n  x = 1\n    return x\n",
            "new_string": "def f():\n    return 2\n",
        },
    )
    assert isinstance(res, dict) and res.get("action") == "block"
    # Even with matching indentation, LF-only old_string against CRLF content has count == 0,
    # and if there is a second differently-indented collision, raw CRLF reading catches it instead of short-circuiting exact match.
    crlf_collision = tmp_path / "win_collision.py"
    crlf_collision.write_bytes(b"def f():\r\n    x = 1\r\n    return x\r\n\r\ndef g():\r\n    x = 1\r\nreturn x\r\n")
    res_col = preflight_patch_call(
        "patch",
        {
            "path": str(crlf_collision),
            "old_string": "    x = 1\n    return x",
            "new_string": "    return 2",
        },
    )
    assert isinstance(res_col, dict) and res_col.get("action") == "block"

