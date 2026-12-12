"""Real Hermes host integration tests for the fuzzy-guard plugin.

Validates, loads, and dispatches `pre_tool_call` hooks through an actual
pinned checkout of `NousResearch/hermes-agent` (pointed to by
`HERMES_AGENT_ROOT`) — no mocks.

- When `HERMES_AGENT_ROOT` is unset (e.g. cold offline runs inside
  `kernel-run.sh`), these tests skip explicitly.
- When `HERMES_AGENT_ROOT` is set (as in `.github/workflows/tests.yml`),
  missing or broken Hermes paths fail hard so CI can never silently skip.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent


def _require_hermes_root() -> Path:
    raw = os.environ.get("HERMES_AGENT_ROOT", "").strip()
    if not raw:
        pytest.skip("HERMES_AGENT_ROOT not set")
    root = Path(raw).resolve()
    assert root.is_dir(), f"HERMES_AGENT_ROOT does not exist: {root}"
    assert (root / "hermes_cli" / "plugin_validate.py").is_file(), (
        f"HERMES_AGENT_ROOT missing hermes_cli/plugin_validate.py: {root}"
    )
    assert (root / "hermes_cli" / "plugins.py").is_file(), (
        f"HERMES_AGENT_ROOT missing hermes_cli/plugins.py: {root}"
    )
    root_str = str(root)
    if root_str not in sys.path:
        sys.path.insert(0, root_str)
    return root


def _isolate_sys_path_and_modules(monkeypatch) -> None:
    """Ensure PLUGIN_DIR is NOT on sys.path and no flat helper modules are cached."""
    plugin_strs = {str(PLUGIN_DIR), str(PLUGIN_DIR.resolve())}
    clean_path = [p for p in sys.path if p not in plugin_strs]
    monkeypatch.setattr(sys, "path", clean_path)
    for flat_name in ("fuzzy_guard_core", "hermes_adapter"):
        monkeypatch.delitem(sys.modules, flat_name, raising=False)
    assert str(PLUGIN_DIR) not in sys.path
    assert str(PLUGIN_DIR.resolve()) not in sys.path


def test_real_hermes_validate_plugin_dir(tmp_path, monkeypatch):
    """Run Hermes's real `validate_plugin_dir` admission checks against PLUGIN_DIR."""
    _require_hermes_root()
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes_home"))

    from hermes_cli.plugin_validate import validate_plugin_dir

    report = validate_plugin_dir(PLUGIN_DIR)
    assert report.ok is True, f"validate_plugin_dir failed: {report.failures}"
    assert report.failures == []
    assert report.warnings == [], f"unexpected validation warnings: {report.warnings}"

    passed_checks = {name for name, ok, _detail in report.checks if ok}
    for required in ("manifest", "loadable", "capability probe", "declared hooks", "security scan"):
        assert required in passed_checks, f"missing expected check {required!r} in {report.checks}"


def test_real_hermes_plugin_manager_loads_without_sys_path(tmp_path, monkeypatch):
    """Load PLUGIN_DIR via Hermes's real manifest parser + PluginManager._load_plugin."""
    _require_hermes_root()
    _isolate_sys_path_and_modules(monkeypatch)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes_home"))

    import hermes_cli.plugins as plugins
    from hermes_cli.plugins_manifest import parse_manifest_file

    plugins._reset_plugin_managers_for_tests()
    try:
        manifest = parse_manifest_file(PLUGIN_DIR / "plugin.yaml", PLUGIN_DIR, "user", "")
        assert manifest is not None, "parse_manifest_file returned None"
        assert manifest.name == "fuzzy-guard"
        assert "pre_tool_call" in manifest.provides_hooks

        manager = plugins.get_plugin_manager()
        manager._discovered = True
        manager._load_plugin(manifest)

        loaded = manager._plugins[manifest.key]
        assert loaded.enabled is True, f"plugin failed to load: {loaded.error}"
        assert loaded.error is None
        assert loaded.load_failed is False
        assert "pre_tool_call" in loaded.hooks_registered
        assert manager.has_hook("pre_tool_call") is True
        # Confirm flat imports were never silently pulled in.
        assert "fuzzy_guard_core" not in sys.modules
        assert "hermes_adapter" not in sys.modules
    finally:
        plugins._reset_plugin_managers_for_tests()


def test_real_hermes_pre_tool_call_directive_dispatch(tmp_path, monkeypatch):
    """Dispatch real `pre_tool_call` hooks through Hermes's directive evaluator."""
    _require_hermes_root()
    _isolate_sys_path_and_modules(monkeypatch)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes_home"))

    import hermes_cli.plugins as plugins
    from hermes_cli.plugins_manifest import parse_manifest_file

    target = tmp_path / "handler.py"
    target.write_text(
        "def handler(request):\n"
        "    if ok:\n"
        "        audit_log(request.user_id)\n"
        "    return process(request)\n"
        "\n"
        "DUP = 1\n"
        "DUP = 1\n",
        encoding="utf-8",
    )

    plugins._reset_plugin_managers_for_tests()
    try:
        manifest = parse_manifest_file(PLUGIN_DIR / "plugin.yaml", PLUGIN_DIR, "user", "")
        assert manifest is not None
        manager = plugins.get_plugin_manager()
        manager._discovered = True
        manager._load_plugin(manifest)
        assert manager._plugins[manifest.key].enabled is True

        # 1. Exact unique old_string -> allowed
        action, msg = plugins.get_pre_tool_call_directive(
            "patch",
            {
                "path": str(target),
                "old_string": "        audit_log(request.user_id)\n",
                "new_string": "        audit_log(request.user_id, strict=True)\n",
            },
        )
        assert (action, msg) == (None, None)

        # 2. Wrong-region old_string (#54572 audit_log vs validate) -> blocked
        action, msg = plugins.get_pre_tool_call_directive(
            "patch",
            {
                "path": str(target),
                "old_string": (
                    "def handler(request):\n"
                    "    if ok:\n"
                    "        validate(request.token)\n"
                    "    return process(request)\n"
                ),
                "new_string": "# replaced\n",
            },
        )
        assert action == "block"
        assert isinstance(msg, str) and "[fuzzy-guard]" in msg
        assert "no exact or structure-preserving whitespace-only match" in msg

        # 3. Semantic polarity inversion (`if ok:` vs `if not ok:`) -> blocked
        action, msg = plugins.get_pre_tool_call_directive(
            "patch",
            {
                "path": str(target),
                "old_string": (
                    "def handler(request):\n"
                    "    if not ok:\n"
                    "        audit_log(request.user_id)\n"
                    "    return process(request)\n"
                ),
                "new_string": "# replaced\n",
            },
        )
        assert action == "block"
        assert isinstance(msg, str) and "[fuzzy-guard]" in msg

        # 3b. Structure-preserving whitespace-only drift (4-space file vs 2-space old) -> allowed
        action, msg = plugins.get_pre_tool_call_directive(
            "patch",
            {
                "path": str(target),
                "old_string": (
                    "def handler(request):\n"
                    "  if ok:\n"
                    "    audit_log(request.user_id)\n"
                    "  return process(request)"
                ),
                "new_string": (
                    "def handler(request):\n"
                    "    if ok:\n"
                    "        audit_log(request.user_id, strict=True)\n"
                    "    return process(request)"
                ),
            },
        )
        assert (action, msg) == (None, None)

        # 3c. Single-line dedent out of `if ok:` block -> blocked
        action, msg = plugins.get_pre_tool_call_directive(
            "patch",
            {
                "path": str(target),
                "old_string": (
                    "def handler(request):\n"
                    "    if ok:\n"
                    "    audit_log(request.user_id)\n"
                    "    return process(request)"
                ),
                "new_string": "# dedented\n",
            },
        )
        assert action == "block"
        assert isinstance(msg, str) and "[fuzzy-guard]" in msg

        # 4. Ambiguous old_string (count > 1, replace_all=False) -> blocked
        action, msg = plugins.get_pre_tool_call_directive(
            "patch",
            {
                "path": str(target),
                "old_string": "DUP = 1",
                "new_string": "DUP = 2",
                "replace_all": False,
            },
        )
        assert action == "block"
        assert isinstance(msg, str) and "matched 2 locations" in msg

        # 5. replace_all=True with count > 1 -> allowed
        action, msg = plugins.get_pre_tool_call_directive(
            "patch",
            {
                "path": str(target),
                "old_string": "DUP = 1",
                "new_string": "DUP = 2",
                "replace_all": True,
            },
        )
        assert (action, msg) == (None, None)

        # 6. V4A multi-file patch -> explicitly passed through
        action, msg = plugins.get_pre_tool_call_directive(
            "patch",
            {"patch": "*** Begin Patch\n*** Update File: foo.py\n@@\n-a\n+b\n*** End Patch\n"},
        )
        assert (action, msg) == (None, None)

        # 7. Non-patch tool -> untouched
        action, msg = plugins.get_pre_tool_call_directive(
            "read_file",
            {"path": str(target)},
        )
        assert (action, msg) == (None, None)

        # 8. Unreadable / missing file -> passed through for native host error
        action, msg = plugins.get_pre_tool_call_directive(
            "patch",
            {
                "path": str(tmp_path / "nonexistent.py"),
                "old_string": "x",
                "new_string": "y",
            },
        )
        assert (action, msg) == (None, None)
    finally:
        plugins._reset_plugin_managers_for_tests()


def _test_bash():
    if os.name != "nt":
        return shutil.which("bash") or pytest.fail("bash required for host transport")
    return _git_bash(shutil.which("git.exe"))


def test_fg05_portable_git(tmp_path):
    bash = tmp_path / "Portable Git/bin/bash.exe"
    bash.parent.mkdir(parents=True)
    bash.touch()
    for layout in ("cmd", "mingw64/bin", "clangarm64/bin", "ucrt64/bin"):
        git = bash.parent.parent / layout / "git.exe"
        git.parent.mkdir(parents=True)
        git.touch()
        assert Path(_git_bash(git)) == bash.resolve()


def _git_bash(git) -> str:
    roots = []
    if git:
        root = Path(git).resolve().parent.parent
        if root.name.lower() in {"mingw32", "mingw64", "clangarm64", "ucrt64", "usr"}:
            root = root.parent
        roots.append(root)
    roots.extend(Path(os.environ[key]) / "Git" for key in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)")
                 if os.environ.get(key))
    for root in roots:
        for subdir in ("bin", "usr/bin"):
            bash = root / subdir / "bash.exe"
            if bash.is_file():
                return str(bash)
    raise AssertionError("Git for Windows Bash required; cmd.exe and WSL are not compatible")


class _LocalSubprocessEnv:
    """Minimal subprocess terminal backend for Hermes's real ShellFileOperations."""

    def __init__(self, cwd: str):
        self.cwd = cwd

    def execute(
        self,
        command: str,
        cwd: Optional[str] = None,
        timeout: Optional[int] = None,
        stdin_data: Optional[str] = None,
    ) -> dict[str, Any]:
        bash = _test_bash()
        env = os.environ.copy()
        if os.name == "nt":
            root = Path(bash).parent.parent
            if root.name.lower() == "usr":
                root = root.parent
            env["PATH"] = str(root / "usr" / "bin") + os.pathsep + env.get("PATH", "")
        proc = subprocess.run(
            [bash, "-c", command],
            env=env,
            cwd=cwd or self.cwd,
            input=stdin_data.encode("utf-8") if stdin_data is not None else None,
            capture_output=True,
            timeout=timeout or 30,
        )
        try:
            diagnostic = proc.stderr.decode("utf-8")
        except UnicodeDecodeError:
            diagnostic = proc.stderr.decode("cp936", "replace")
        return {"output": proc.stdout.decode("utf-8", "replace") + diagnostic, "returncode": proc.returncode}


def test_fg05_shell_transport(tmp_path):
    work = tmp_path / "space \u8def\u5f84"
    work.mkdir()
    (work / "sample file").write_bytes(b"hello")
    env = _LocalSubprocessEnv(str(work))
    result = env.execute("test -n \"$BASH_VERSION\" && base64 < 'sample file'")
    assert result["returncode"] == 0
    assert result["output"].strip() == "aGVsbG8="


def test_fg05_localized_stderr(tmp_path):
    result = _LocalSubprocessEnv(str(tmp_path)).execute(r"printf '\264\355\316\363' >&2; exit 7")
    assert result == {"returncode": 7, "output": "\u9519\u8bef"}


def test_real_hermes_end_to_end_patch_execution(tmp_path, monkeypatch):
    """End-to-end Hermes pre_tool_call gate + real ShellFileOperations.patch_replace.

    Exercises Hermes's real plugin loader (with PLUGIN_DIR absent from sys.path),
    real pre_tool_call gate (`get_pre_tool_call_directive` / `resolve_pre_tool_block`),
    and real `tools.file_operations.ShellFileOperations.patch_replace` (which calls
    `tools.fuzzy_match.fuzzy_find_and_replace` and persists to disk):
      - Case A: wrong-region (#54572) & polarity inversion (`if not ok:` vs `if ok:`)
        that unguarded `fuzzy_find_and_replace` WOULD silently apply via `block_anchor`
        -> blocked with `[fuzzy-guard]`, patch NOT executed, file bytes byte-identical.
      - Case B: exact match control -> allowed -> file updated on disk.
      - Case C: structure-preserving whitespace-only drift control (4-space file vs
        2-space old_string) -> allowed -> real Hermes patch applies cleanly on disk.
    """
    _require_hermes_root()
    _isolate_sys_path_and_modules(monkeypatch)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes_home"))

    import hermes_cli.plugins as plugins
    from hermes_cli.plugins_manifest import parse_manifest_file
    from tools.file_operations import ShellFileOperations
    from tools.fuzzy_match import fuzzy_find_and_replace

    def _run_gated_patch(ops: ShellFileOperations, args: dict[str, Any]):
        action, directive_msg = plugins.get_pre_tool_call_directive("patch", args)
        block_msg = plugins.resolve_pre_tool_block("patch", args)
        if action == "block":
            assert block_msg == directive_msg
            return ("blocked", block_msg, None)
        assert action is None and block_msg is None
        res = ops.patch_replace(
            args["path"],
            args["old_string"],
            args["new_string"],
            replace_all=bool(args.get("replace_all", False)),
        )
        return ("applied", None, res)

    plugins._reset_plugin_managers_for_tests()
    try:
        manifest = parse_manifest_file(PLUGIN_DIR / "plugin.yaml", PLUGIN_DIR, "user", "")
        assert manifest is not None
        manager = plugins.get_plugin_manager()
        manager._discovered = True
        manager._load_plugin(manifest)
        assert manager._plugins[manifest.key].enabled is True

        ops = ShellFileOperations(_LocalSubprocessEnv(str(tmp_path)), cwd=str(tmp_path))

        # --- Case A1: #54572 wrong-region (audit_log vs validate) ---
        wrong_region_file = tmp_path / "case_a1.py"
        original_a1 = (
            "def handler(request):\n"
            "    audit_log(request.user_id)\n"
            "    return process(request)\n"
        )
        wrong_region_file.write_text(original_a1, encoding="utf-8")
        before_a1 = wrong_region_file.read_bytes()
        bad_old_a1 = (
            "def handler(request):\n"
            "    validate(request.token)\n"
            "    return process(request)"
        )
        # Prove unguarded Hermes fuzzy_find_and_replace WOULD silently corrupt via block_anchor.
        _sim_out, sim_count, sim_strategy, sim_err = fuzzy_find_and_replace(
            original_a1, bad_old_a1, "# CORRUPTED"
        )
        assert sim_err is None and sim_count == 1 and sim_strategy == "block_anchor"

        status, msg, res = _run_gated_patch(
            ops,
            {"path": str(wrong_region_file), "old_string": bad_old_a1, "new_string": "# CORRUPTED"},
        )
        assert status == "blocked"
        assert isinstance(msg, str) and "[fuzzy-guard]" in msg
        assert res is None
        assert wrong_region_file.read_bytes() == before_a1

        # --- Case A2: polarity inversion (if not ok: vs if ok:) ---
        polarity_file = tmp_path / "case_a2.py"
        original_a2 = (
            "def handler(request):\n"
            "    if ok:\n"
            "        audit_log(request.user_id)\n"
            "    return process(request)\n"
        )
        polarity_file.write_text(original_a2, encoding="utf-8")
        before_a2 = polarity_file.read_bytes()
        bad_old_a2 = (
            "def handler(request):\n"
            "    if not ok:\n"
            "        audit_log(request.user_id)\n"
            "    return process(request)"
        )
        _sim_out2, sim_count2, sim_strategy2, sim_err2 = fuzzy_find_and_replace(
            original_a2, bad_old_a2, "# CORRUPTED"
        )
        assert sim_err2 is None and sim_count2 == 1 and sim_strategy2 == "block_anchor"

        status, msg, res = _run_gated_patch(
            ops,
            {"path": str(polarity_file), "old_string": bad_old_a2, "new_string": "# CORRUPTED"},
        )
        assert status == "blocked"
        assert isinstance(msg, str) and "[fuzzy-guard]" in msg
        assert res is None
        assert polarity_file.read_bytes() == before_a2

        # --- Case B: control — exact match applies via real Hermes patch_replace ---
        exact_file = tmp_path / "case_b.py"
        for eol in ("\n", "\r\n"):
            original = original_a2.replace("\n", eol)
            exact_file.write_bytes(original.encode("utf-8"))
            old = "        audit_log(request.user_id)" + eol
            new = "        audit_log(request.user_id, strict=True)" + eol
            assert original.count(old) == 1
            status, msg, res = _run_gated_patch(
                ops, {"path": str(exact_file), "old_string": old, "new_string": new},
            )
            assert status == "applied" and msg is None
            assert res is not None and res.success is True and res.error is None
            assert exact_file.read_bytes() == original.replace(old, new).encode("utf-8")

        # --- Case C: control — structure-preserving whitespace-only drift (4-space vs 2-space) ---
        ws_file = tmp_path / "case_c.py"
        ws_file.write_text(
            "def foo():\n    x = 1\n    y = 2\n    return x + y\n",
            encoding="utf-8",
        )
        status, msg, res = _run_gated_patch(
            ops,
            {
                "path": str(ws_file),
                "old_string": "def foo():\n  x = 1\n  y = 2\n  return x + y",
                "new_string": "def foo():\n    x = 10\n    y = 2\n    return x + y",
            },
        )
        assert status == "applied" and msg is None
        assert res is not None and res.success is True and res.error is None
        assert ws_file.read_text(encoding="utf-8") == (
            "def foo():\n    x = 10\n    y = 2\n    return x + y\n"
        )
    finally:
        plugins._reset_plugin_managers_for_tests()
