"""Full means every tracked test module, on every target."""
from pathlib import Path
import xml.etree.ElementTree as ET
import pytest
import yaml

from checks import full_suite as suite

ROOT = Path(__file__).resolve().parents[1]


def test_full_suite_on_each_supported_platform():
    jobs = yaml.safe_load((ROOT/'.github/workflows/tests.yml').read_bytes())['jobs']
    full = jobs['full']
    targets = full['strategy']['matrix']['include']
    assert {(v['os'], v['arch'], v['py']) for v in targets} >= {
        ('ubuntu-24.04','x64','3.12'), ('ubuntu-24.04','x64','3.13'),
        ('ubuntu-24.04-arm','arm64','3.11'), ('windows-2025','x64','3.12'),
        ('macos-15','arm64','3.12'), ('windows-11-arm','arm64','3.14')}
    step, = [s for s in full['steps'] if 'python -I checks/full_suite.py --out native.xml' in s.get('run','').splitlines()]
    assert full['strategy']['fail-fast'] is False
    assert all('if' not in s and 'continue-on-error' not in s for s in (full, step))
    assert set(jobs['test']['needs']) == {'full', 'core315'} and 'always()' in jobs['test']['if']
    assert 'needs.full.result' in str(jobs['test']['steps'])


def test_reports_reject_missing_skipped_or_duplicate_cases(tmp_path):
    root = tmp_path/'Program Files/Git'
    (root/'usr/bin').mkdir(parents=True)
    for f in ('bash.exe', 'sh.exe'):
        (root/'usr/bin'/f).touch()
    for exe in (tmp_path/'shim/git.exe', None, root/'mingw64/bin/git.exe'):
        assert suite.git_bash(exe, {'ProgramFiles':str(root.parent)}) == (root,root/'usr/bin/bash.exe')
    assert suite.git_bash(root/'ucrt64/bin/git.exe', {}) == (root, root/'usr/bin/bash.exe')
    assert suite.git_bash(None, {'PROGRAMFILES':str(root.parent)}) == (root, root/'usr/bin/bash.exe')
    with pytest.raises(RuntimeError):
        suite.git_bash(None, {})
    case = ET.fromstring('<testcase classname="bot.test_sample" name="test_a"/>')
    assert suite.check([case], {'bot.test_sample':1})
    skipped = ET.fromstring('<testcase classname="bot.test_sample" name="test_a"><skipped/></testcase>')
    for rows, counts in (([], {}), ([case, case], {'bot.test_sample':2}), ([skipped], {'bot.test_sample':1}),
                         ([case], {'bot.test_sample':2}), ([case], {'bot.test_other':1})):
        with pytest.raises(ValueError):
            suite.check(rows, counts)


def test_real_host_and_explicit_lf_fixtures_are_available():
    directory = ROOT/'conversions/54572-fuzzy-guard'
    assert 'test_fg05_shell_transport' in (directory/'test_hermes_host.py').read_text(encoding='utf-8')
    assert 'big_file.write_bytes' in (directory/'test_fuzzy_guard.py').read_text(encoding='utf-8')
