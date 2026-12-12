"""Behavioral tests for kernel/merge_receipt.py: capture, verify, replay, tamper rejection.

Builds a synthetic mini-repo with its own toy kernel/probes.py + cases.json and a
one-file "fix", then exercises the real capture/verify path end to end:
- capture on (base, candidate, merge) produces a receipt that verify() accepts;
- replay (re-capture) is deterministic;
- a tampered stage log is rejected;
- a merge commit whose parents/tree do not match base+candidate is rejected.
"""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "kernel"))
import merge_receipt

TOY_PROBE = '''import json, sys
from pathlib import Path
repo, case, mode = sys.argv[1:]
content = (Path(repo) / "src" / "value.txt").read_text().strip()
passed = content == "good"
print(json.dumps({"case": case, "mode": mode, "passed": passed}, sort_keys=True))
raise SystemExit(0 if passed else 1)
'''
TOY_CASES = {"fixed-value": {"finding": "TOY-01", "source": "src/value.txt"}}


def git(directory, *args, **kwargs):
    return subprocess.check_output(["git", "-C", str(directory), *args], text=True, **kwargs).strip()


@pytest.fixture
def mini_repo(tmp_path):
    repo = tmp_path / "mini"
    repo.mkdir()
    git(repo, "init", "--initial-branch=main")
    git(repo, "config", "user.name", "t")
    git(repo, "config", "user.email", "t@example.invalid")
    (repo / "kernel").mkdir()
    (repo / "src").mkdir()
    (repo / "kernel" / "probes.py").write_text(TOY_PROBE)
    (repo / "kernel" / "cases.json").write_text(json.dumps({}))
    (repo / "src" / "value.txt").write_text("bad\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    base = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-qb", "candidate")
    (repo / "src" / "value.txt").write_text("good\n")
    (repo / "kernel" / "cases.json").write_text(json.dumps(TOY_CASES))
    git(repo, "commit", "-qam", "fix")
    candidate = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "-q", "--no-ff", "candidate", "-m", "merge fix")
    merge = git(repo, "rev-parse", "HEAD")
    return repo, base, candidate, merge


def test_capture_verify_and_replay_roundtrip(mini_repo, tmp_path):
    repo, base, candidate, merge = mini_repo
    out = tmp_path / "receipt"
    evidence = merge_receipt.capture(repo, base, candidate, merge, out)
    assert evidence["base"] == base and evidence["candidate"] == candidate and evidence["merge"] == merge
    assert set(evidence["cases"]) == {"fixed-value"}
    stages = evidence["cases"]["fixed-value"]["stages"]
    assert set(stages) == {"base", "merged", "allowed", "withdrawn"}
    assert stages["base"]["exit"] == 1 and stages["merged"]["exit"] == 0
    assert stages["allowed"]["exit"] == 0 and stages["withdrawn"]["exit"] == 1
    assert merge_receipt.verify(repo, out) == json.loads((out / "receipt.json").read_text())


def test_verify_rejects_tampered_stage_log(mini_repo, tmp_path):
    repo, base, candidate, merge = mini_repo
    out = tmp_path / "receipt"
    merge_receipt.capture(repo, base, candidate, merge, out)
    # Same JSON content, different bytes: only the sha256 binding can catch this.
    log = out / "fixed-value-merged.json"
    log.write_bytes(log.read_bytes() + b"\n")
    with pytest.raises(ValueError):
        merge_receipt.verify(repo, out, replay=False)
    # Content flip with untouched length class: the observation check catches it.
    merge_receipt.capture(repo, base, candidate, merge, out)
    log.write_bytes(log.read_bytes().replace(b"true", b"false"))
    with pytest.raises(ValueError):
        merge_receipt.verify(repo, out, replay=False)


def test_capture_rejects_merge_not_bound_to_base_and_candidate(mini_repo, tmp_path):
    repo, base, candidate, merge = mini_repo
    # A fresh unrelated merge of candidate into a moved main is NOT the recorded (base, candidate) pair.
    git(repo, "checkout", "-q", "main")
    (repo / "src" / "unrelated.txt").write_text("elsewhere\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "main moved")
    moved = git(repo, "rev-parse", "HEAD")
    with pytest.raises(ValueError, match="parents|tree"):
        merge_receipt.capture(repo, base, candidate, moved, tmp_path / "r2")


def test_capture_refuses_policy_divergent_case_loudly(tmp_path):
    """A case whose tree policy is warn-not-block can never be receipted: capture must fail loudly.

    This pins the known boundary with the verbatim-adopted harness: this repo's
    required-instruments probe returns passed=False in regression mode even on
    the fixed tree (documented warn-not-block policy), so STAGES' merged
    expectation (True) is unreachable and capture() raises instead of issuing a
    false receipt. If the policy ever flips to blocking, the case becomes
    receipt-eligible with no harness change.
    """
    repo = tmp_path / "mini"
    repo.mkdir()
    git(repo, "init", "--initial-branch=main")
    git(repo, "config", "user.name", "t")
    git(repo, "config", "user.email", "t@example.invalid")
    (repo / "kernel").mkdir()
    (repo / "src").mkdir()
    warn_not_block = TOY_PROBE.replace('passed = content == "good"',
                                       'passed = (content == "good") if mode == "allow" else False')
    (repo / "kernel" / "probes.py").write_text(warn_not_block)
    (repo / "kernel" / "cases.json").write_text(json.dumps({}))
    (repo / "src" / "value.txt").write_text("bad\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    base = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-qb", "candidate")
    (repo / "src" / "value.txt").write_text("good\n")
    (repo / "kernel" / "cases.json").write_text(json.dumps(TOY_CASES))
    git(repo, "commit", "-qam", "fix with warn-not-block policy")
    candidate = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "-q", "--no-ff", "candidate", "-m", "merge fix")
    merge = git(repo, "rev-parse", "HEAD")
    with pytest.raises(ValueError, match="invalid observation"):
        merge_receipt.capture(repo, base, candidate, merge, tmp_path / "receipt")
    assert not (tmp_path / "receipt" / "receipt.json").exists()


def test_case_selection_ignores_base_only_revision(mini_repo):
    repo, base, candidate, merge = mini_repo
    git(repo, 'checkout', '-q', '--detach', base)
    folder = repo / 'checks/cases'
    folder.mkdir(parents=True)
    (folder / 'other.json').write_text(json.dumps(TOY_CASES['fixed-value']), encoding='utf-8')
    (folder / 'other.py').write_text(TOY_PROBE, encoding='utf-8')
    git(repo, 'add', 'checks')
    git(repo, 'commit', '-qm', 'independent fix')
    other = git(repo, 'rev-parse', 'HEAD')
    git(repo, 'merge', '-q', '--no-ff', candidate, '-m', 'merge fix')
    result = git(repo, 'rev-parse', 'HEAD')
    assert set(merge_receipt.lookup_cases(repo, other, result)) == {'fixed-value'}
    assert set(merge_receipt.lookup_cases(repo, candidate, result)) == {'other'}


def test_probe_only_revision_is_selected(mini_repo):
    repo, _, _, _ = mini_repo
    folder = repo / 'checks/cases'
    folder.mkdir(parents=True)
    (folder / 'single.json').write_text(json.dumps(TOY_CASES['fixed-value']), encoding='utf-8')
    probe = folder / 'single.py'
    probe.write_text(TOY_PROBE, encoding='utf-8')
    git(repo, 'add', 'checks')
    git(repo, 'commit', '-qm', 'component case')
    base = git(repo, 'rev-parse', 'HEAD')
    probe.write_text(TOY_PROBE + '\n# revised probe\n', encoding='utf-8')
    git(repo, 'commit', '-qam', 'revise probe only')
    assert set(merge_receipt.lookup_cases(repo, base, 'HEAD')) == {'single'}


def test_docs_exempt_only_their_own_pins(mini_repo):
    import hashlib
    repo, _, _, base = mini_repo
    pins = repo / 'checks/pins/view.sha256'
    pins.parent.mkdir(parents=True)
    (repo / 'README.md').write_bytes(b'notes\n')
    digest = hashlib.sha256(b'notes\n').hexdigest()
    pins.write_bytes(f'{digest}  README.md\n'.encode())
    git(repo, 'add', '.')
    git(repo, 'commit', '-qm', 'only documentation')
    assert not merge_receipt.lookup_cases(repo, base, 'HEAD')
    pins.write_bytes(pins.read_bytes() + f'{digest}  src/value.txt\n'.encode())
    git(repo, 'commit', '-qam', 'unrelated pin')
    with pytest.raises(ValueError, match='new or revised case'):
        merge_receipt.lookup_cases(repo, base, 'HEAD')


def test_replay_watches_inventory_and_probes():
    import yaml
    workflow = ROOT / '.github/workflows/replay.yml'
    paths = yaml.load(workflow.read_bytes(), Loader=yaml.BaseLoader)['on']['pull_request']['paths']
    assert {'checks/cases.json', 'checks/probes.py', 'checks/cases/*.json', 'checks/cases/*.py'} <= set(paths)
