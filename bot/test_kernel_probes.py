"""Run the pinned comparative probes (checks/probes.py and component cases) against this tree.

Each case runs in allow mode (normal behavior must hold) and deny mode (the
regression must be caught). The single deny-mode exception is
``required-instruments``: this tree's policy is a non-blocking warning with a
failed/missing-instrument summary instead of xngg1021's blocking gate. That is
a deliberate, documented policy difference (see bot/README.md); pinning the
False here makes any silent behavior flip loud instead of invisible.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
PROBE = ROOT / "checks" / "probes.py"
CASES = json.loads((ROOT / "checks" / "cases.json").read_text(encoding="utf-8"))

COMPONENTS = {p.stem: p for p in (ROOT / "checks/cases").glob("*.json")}
ALL = {**CASES, **{k: json.loads(p.read_bytes()) for k, p in COMPONENTS.items()}}

# Documented policy difference: warn-not-block for missing instruments.
DENY_EXPECTED = {"required-instruments": False}


def run_probe(case: str, mode: str) -> dict:
    probe = COMPONENTS[case].with_suffix(".py") if case in COMPONENTS else PROBE
    result = subprocess.run(
        [sys.executable, "-I", str(probe), str(ROOT), case, mode],
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert not result.stderr, f"{case}/{mode} stderr: {result.stderr[:400]}"
    return json.loads(result.stdout), result.returncode


@pytest.mark.parametrize("case", sorted(ALL))
def test_probe_allow_mode(case):
    observation, rc = run_probe(case, "allow")
    assert observation == {"case": case, "mode": "allow", "passed": True}
    assert rc == 0


@pytest.mark.parametrize("case", sorted(ALL))
def test_probe_deny_mode(case):
    expected = DENY_EXPECTED.get(case, True)
    observation, rc = run_probe(case, "deny")
    assert observation == {"case": case, "mode": "deny", "passed": expected}
    assert rc == int(not expected)


def test_cases_json_matches_probe_dispatch():
    source = PROBE.read_text(encoding="utf-8")
    declared = set(CASES)
    assert declared, "cases.json must not be empty"
    dispatch = re.search(r"probe = \{([^}]+)\}", source)
    assert dispatch, "probes.py dispatch table not found"
    dispatched = set(re.findall(r'"([a-z0-9-]+)":', dispatch.group(1)))
    assert declared == dispatched, f"cases/dispatch mismatch: {declared ^ dispatched}"


def test_every_declared_case_maps_to_a_finding_and_source():
    assert set(COMPONENTS).isdisjoint(CASES)
    assert set(COMPONENTS) == {p.stem for p in (ROOT / "checks/cases").glob("*.py")}
    for case, spec in ALL.items():
        assert re.fullmatch(r"[a-z0-9-]+", case)
        assert set(spec) in ({"finding", "source"}, {"finding", "source", "also"})
        if "also" in spec:
            assert isinstance(spec["also"], list) and spec["also"]
        paths = [spec["source"], *spec.get("also", [])]
        assert len(set(paths)) == len(paths)
        for source in paths:
            assert isinstance(source, str) and (ROOT / source).is_file(), f"{case}: missing source {source}"
            assert (ROOT / source).resolve().is_relative_to(ROOT)
