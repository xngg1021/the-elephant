"""hermes_adapter — Hermes host adapter for fuzzy-guard (Option 1).

Two distinct seams live here:

1. ``preflight_patch_call(tool_name, args)`` — the live Hermes ``pre_tool_call``
   hook seam implementing **Option 1** (re-read file + structure-preserving
   preflight). At ``pre_tool_call`` time, Hermes passes only the raw tool
   parameters (for ``patch``: replace-mode ``{path, old_string, new_string,
   replace_all?}`` or V4A-mode ``{patch}``), never internal ``fuzzy_match.py``
   strategy state. Hermes's directive evaluator only honors
   ``{"action": "block", "message": "<non-empty>"}``, ``"approve"``, or
   ``"modify"``.

   Replace-mode calls use the task's local workspace and the host's BOM-free
   byte-decoded view of the file. Exact matches take precedence. Fallback
   requires safe, disjoint whole-line matches; remote namespaces and V4A
   update hunks cannot be inspected safely by this hook and are blocked.
   Ambiguous shapes are left to the host's argument validator.

2. ``apply_guard(strategy_name, matches, content, old_string)`` — the advisory /
   PR #54575 reference seam for callers studying or patching
   ``tools/fuzzy_match.py`` directly. Never used as sole write authorization
   for code.
"""
from __future__ import annotations

import logging
import os
import re
from typing import Any, Optional

from .fuzzy_guard_core import (
    _find_whitespace_only_matches_checked,
    find_whitespace_only_matches,
    similar_matches,
)

# The two strategies that can accept a region whose content differs from
# old_string by more than formatting. They run only after every
# formatting-tolerant strategy has failed, so when they fire, old_string is
# not present except as an approximate shape.
SIMILARITY_STRATEGIES = frozenset({"block_anchor", "context_aware"})

logger = logging.getLogger(__name__)

_LOGGED_PASSTHROUGH_REASONS: set[str] = set()


def _log_passthrough_once(reason: str, detail: str) -> None:
    """Emit an INFO log at most once per pass-through reason."""
    if reason not in _LOGGED_PASSTHROUGH_REASONS:
        _LOGGED_PASSTHROUGH_REASONS.add(reason)
        logger.info("[fuzzy-guard] pass-through (%s): %s", reason, detail)


def _reset_passthrough_log_state() -> None:
    """Reset the log-once guard (for deterministic tests)."""
    _LOGGED_PASSTHROUGH_REASONS.clear()


def _v4a_has_update(body: str) -> bool:
    # Hermes uses the last Begin before the first End; both are optional.
    has_update = False
    for line in body.split("\n"):
        if re.fullmatch(r"\*\*\*\s*End\s+Patch\s*", line):
            break
        if re.fullmatch(r"\*\*\*\s*Begin\s+Patch\s*", line):
            has_update = False
        elif re.match(r"\*\*\*\s*Update\s+File:", line):
            has_update = True
    return has_update


def preflight_patch_call(
    tool_name: str = "", args: Optional[dict[str, Any]] = None, *, task_id: str = "default"
) -> Optional[dict[str, str]]:
    """Preflight a Hermes ``patch`` tool call at ``pre_tool_call`` time (Option 1).

    Return a block directive for unsafe matches or unsupported namespaces;
    return None to defer other tools, native argument/read errors, and safe
    matches to Hermes. Preflight is a snapshot, not a lock on the later write.
    """
    if tool_name != "patch":
        return None

    if not isinstance(args, dict):
        _log_passthrough_once(
            "unknown_shape",
            f"non-dict patch args ({type(args).__name__}); passing through",
        )
        return None

    path = args.get("path")
    old_string = args.get("old_string")
    body = args.get("patch")
    if isinstance(body, str) and body.strip():
        replace_signal = bool(path) or bool(old_string)
        mode = args.get("mode")
        if replace_signal and mode not in ("replace", "patch"):
            # Ambiguous shape: Hermes rejects it without touching any file.
            return None
        if not replace_signal or mode == "patch":
            if _v4a_has_update(body):
                return {"action": "block", "message": "[fuzzy-guard] V4A update hunks require replace-mode preflight."}
            _log_passthrough_once("v4a_patch", "V4A call without update hunks")
            return None

    if not isinstance(path, str) or not path or not isinstance(old_string, str) or not old_string:
        _log_passthrough_once(
            "unknown_shape",
            "patch call missing non-empty string path/old_string; passing through",
        )
        return None

    try:
        from terminal_backends.workspace_paths import _resolve_path_for_task, _terminal_env_type_for_task
        from terminal_backends.hosted_scope import hosted_scope
    except ModuleNotFoundError as exc:
        # Standalone cold API: only an absolute local path is self-identifying.
        if exc.name != "terminal_backends" or not os.path.isabs(path) or os.getenv("TERMINAL_ENV", "local") != "local":
            return {"action": "block", "message": "[fuzzy-guard] Workspace resolver unavailable."}
        resolved = path
    except ImportError:
        return {"action": "block", "message": "[fuzzy-guard] Unsupported workspace resolver."}
    else:
        try:
            if hosted_scope() is not None or _terminal_env_type_for_task(task_id) != "local":
                return {"action": "block", "message": "[fuzzy-guard] Cannot inspect a non-local workspace."}
            resolved = _resolve_path_for_task(path, task_id)
        except Exception:
            return {"action": "block", "message": "[fuzzy-guard] Cannot resolve target in the task workspace."}
    try:
        with open(resolved, "rb") as fh:
            content = fh.read().decode("utf-8-sig", "surrogateescape")
    except (OSError, ValueError) as exc:
        _log_passthrough_once(
            "unreadable_file",
            f"cannot read target file ({type(exc).__name__}); passing through for native host error",
        )
        return None

    count = content.count(old_string)
    replace_all = bool(args.get("replace_all"))

    if count == 1:
        return None

    if count > 1:
        if replace_all:
            return None
        return {
            "action": "block",
            "message": (
                f"[fuzzy-guard] Blocked patch on {path}: old_string matched "
                f"{count} locations (exact unique span required when replace_all "
                "is false). Include more surrounding context."
            ),
        }

    # Hermes corrects escape drift before choosing a region. Never authorize
    # a whitespace match if the host would instead use a different anchor.
    new_string = args["new_string"] if isinstance(args.get("new_string"), str) else ""
    if "\\" in old_string:
        try:
            from tools.escape_drift_autocorrect import maybe_correct_escape_drift
            anchor, _, _ = maybe_correct_escape_drift(old_string, new_string, content)
        except (ImportError, ValueError):
            return {"action": "block", "message": "[fuzzy-guard] Cannot verify escaped anchor. Use exact text."}
        if anchor != old_string:
            return {"action": "block", "message": "[fuzzy-guard] Escape correction changes the anchor. Use exact text."}

    ws_matches, structural_mismatches = _find_whitespace_only_matches_checked(
        content, old_string, new_string
    )
    if not ws_matches:
        return {
            "action": "block",
            "message": (
                f"[fuzzy-guard] Blocked patch on {path}: old_string has no exact "
                "or structure-preserving whitespace-only match in file (would enter "
                "fuzzy fallback, issue #54572). Re-read the file and pass an exact "
                "unique old_string."
            ),
        }

    if structural_mismatches > 0:
        return {
            "action": "block",
            "message": (
                f"[fuzzy-guard] Blocked patch on {path}: old_string matched "
                f"{structural_mismatches} additional location(s) with differing "
                "indentation structure. Re-read the file and pass an exact unique "
                "old_string."
            ),
        }

    if not replace_all and len(ws_matches) > 1:
        return {
            "action": "block",
            "message": (
                f"[fuzzy-guard] Blocked patch on {path}: old_string matched "
                f"{len(ws_matches)} whitespace-only locations (unique match "
                "required when replace_all is false). Include more surrounding context."
            ),
        }

    return None


def apply_guard(strategy_name, matches, content, old_string):
    """Advisory / PR #54575 reference seam for ``tools/fuzzy_match.py``.

    Never used as sole write authorization for code; distinct from
    ``preflight_patch_call`` (which runs at the ``pre_tool_call`` hook boundary).
    """
    if strategy_name not in SIMILARITY_STRATEGIES:
        return matches
    return similar_matches(matches, content, old_string)


__all__ = [
    "_reset_passthrough_log_state",
    "apply_guard",
    "find_whitespace_only_matches",
    "logger",
    "preflight_patch_call",
]
