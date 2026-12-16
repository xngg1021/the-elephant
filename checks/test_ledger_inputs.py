"""Only a publication on the requested history qualifies as a ledger input."""
from pathlib import Path
import subprocess

import pytest
import yaml

from checks.delivery import check_delivery
from kernel.exports import PIN, expected_pin, locate


@pytest.mark.parametrize('change', ['published', 'other-branch', 'removed', 'edited'])
def test_publication_belongs_to_the_requested_tip(tmp_path, change):
    def git(*args):
        return subprocess.check_output(
            ['git', '-c', 'user.name=Test', '-c', 'user.email=t@example.invalid', *args],
            cwd=tmp_path, text=True).strip()

    git('init', '-q')
    git('commit', '--allow-empty', '-qm', 'archive')
    archive = git('rev-parse', 'HEAD')
    pin = tmp_path / PIN
    pin.parent.mkdir()
    pin.write_bytes(expected_pin())
    git('add', '.')
    git('commit', '-qm', 'published')
    edition = git('rev-parse', 'HEAD')
    if change == 'removed':
        pin.unlink()
    elif change == 'edited':
        pin.write_bytes(expected_pin() + b' ')
    git('commit', '--allow-empty', '-qam', 'new tip')
    if change == 'published':
        assert locate(tmp_path, 'HEAD') == edition
    else:
        tip = archive if change == 'other-branch' else 'HEAD'
        with pytest.raises(ValueError, match='no matching edition'):
            check_delivery(tmp_path, tip, tmp_path)
        assert not any((tmp_path / p).exists() for p in ['ledger', 'ledger-tip'])


def test_pr_and_main_verify_the_live_ledger_without_a_substitute():
    path = Path(__file__).resolve().parents[1] / '.github/workflows/edition.yml'
    workflow = yaml.load(path.read_bytes(), Loader=yaml.BaseLoader)
    assert workflow['on']['pull_request'] == ''
    assert 'main' in workflow['on']['push']['branches']
    job = workflow['jobs']['ledger']
    step, = [s for s in job['steps'] if 'checks.delivery' in s.get('run', '')]
    assert all('if' not in node and 'continue-on-error' not in node for node in (step, job))
    lines = step['run'].splitlines()
    fetch = lines.index('git fetch --no-tags origin refs/heads/ops-state')
    assert lines[0] == 'set -euo pipefail'
    delivery = lines.index('python -m checks.delivery FETCH_HEAD "$RUNNER_TEMP"')
    assert fetch < delivery
    policy = lines[fetch+1:delivery]
    if policy:
        assert step['env']['FORK'] == '${{ github.event.repository.fork }}'
        assert policy[0] == 'if [[ "$GITHUB_EVENT_NAME" == pull_request && "$FORK" == true && "$GITHUB_BASE_REF" == review/*/base ]]; then'
        assert policy[-2] == 'fi'
        assert 'git merge-base --is-ancestor "$archive" FETCH_HEAD' in step['run']
        assert 'git diff --exit-code --no-renames --diff-filter=a "$archive" FETCH_HEAD' in step['run']
        assert policy[-1] == 'echo "Checking ledger $(git rev-parse FETCH_HEAD)"'
