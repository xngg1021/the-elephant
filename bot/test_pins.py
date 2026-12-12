"""The Git inventory and checkout must agree, including the pin sheets."""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def run(repo, *args):
    return subprocess.run([sys.executable, str(ROOT / 'checks/pins.py'), *args], cwd=repo,
                          text=True, capture_output=True)


def test_pins_reject_drift_and_extra_paths(tmp_path):
    git = lambda *args: subprocess.check_call(['git', '-C', str(tmp_path), *args])
    git('init', '-q')
    folder = tmp_path / 'checks/pins'
    folder.mkdir(parents=True)
    file = tmp_path / 'sample'
    file.write_bytes(b'text\n')
    sheet = folder / 'sample.sha256'
    sheet.write_bytes(b'-  sample\n')
    assert run(tmp_path, '--refresh').returncode == 0
    git('add', '.')
    git('-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-qm', 'fixture')
    assert run(tmp_path).returncode == 0
    file.write_bytes(b'text\r\n')
    assert 'sample' in run(tmp_path).stderr
    assert run(tmp_path, '--refresh').returncode == 0
    assert run(tmp_path).returncode != 0  # Uncommitted pins cannot bless a dirty tree.
    file.write_bytes(b'text\n')
    assert run(tmp_path, '--refresh').returncode == 0
    (tmp_path / 'extra').write_bytes(b'x')
    git('add', 'extra')
    git('-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-qm', 'extra')
    assert 'inventory' in run(tmp_path).stderr


@pytest.mark.parametrize('name', ['CAFÉ.md', 'cafe\u0301.md', 'café.md'])
def test_pins_reject_aliases(tmp_path, name):
    folder = tmp_path / 'checks/pins'
    folder.mkdir(parents=True)
    (folder / 'sample.sha256').write_bytes(f'-  café.md\n-  {name}\n'.encode())
    assert 'duplicate' in run(tmp_path, '--refresh').stderr


def test_sheet_name_cannot_alias_an_inventory_row(tmp_path):
    folder = tmp_path / 'checks/pins'
    folder.mkdir(parents=True)
    (folder / 'a.sha256').write_bytes(b'-  checks/pins/A.sha256\n')
    assert 'duplicate' in run(tmp_path, '--refresh').stderr


def test_historical_receipt_uses_reviewed_sheets(tmp_path):
    import json
    script = (ROOT / 'kernel/historical.sh').read_text(encoding='utf-8')
    stage = script.split('# --- SHA-bound receipts ---', 1)[1]
    body = stage.split("<<'PY'\n", 1)[1].split('\nPY\n', 1)[0]
    subprocess.run([sys.executable, '-', str(ROOT), str(tmp_path)], input=body.encode(),
                   cwd=tmp_path, check=True)
    receipt = json.loads((tmp_path / 'receipts.json').read_bytes())
    assert receipt['algorithm'] == 'sha256' and receipt['generated_at'].endswith('Z')
    expected = {}
    for sheet in (ROOT / 'checks/pins').glob('*.sha256'):
        for line in sheet.read_text(encoding='utf-8').splitlines():
            digest, name = line.split('  ', 1)
            expected[name] = digest
    assert receipt['files'] == expected
