"""fuzzy-guard — Hermes plugin entry point for replace-mode patch preflight (Option 1).

``register(ctx)`` binds ``on_pre_tool_call`` to Hermes's ``pre_tool_call``
hook. For replace-mode ``patch`` calls (``path`` + ``old_string``), the hook
re-reads the target file on disk, allows unique exact matches (or ``>= 1`` when
``replace_all`` is true) and unique structure-preserving whitespace-only matches,
and blocks all other replace-mode calls with Hermes's real veto directive
``{"action": "block", "message": ...}`` before Hermes's fuzzy fallback
(issue #54572) can run. Non-local targets and V4A update hunks are blocked;
unknown shapes and missing local files defer to native errors.
"""
from __future__ import annotations

from typing import Any, Optional

from .hermes_adapter import apply_guard, preflight_patch_call

__all__ = ["apply_guard", "on_pre_tool_call", "preflight_patch_call", "register"]


def on_pre_tool_call(
    tool_name: str = "", args: Optional[dict[str, Any]] = None, task_id: str = "", **_
) -> Optional[dict[str, str]]:
    """pre_tool_call consumer: Option 1 preflight for replace-mode patch."""
    return preflight_patch_call(tool_name=tool_name, args=args, task_id=task_id or "default")


def register(ctx) -> None:
    ctx.register_hook("pre_tool_call", on_pre_tool_call)
