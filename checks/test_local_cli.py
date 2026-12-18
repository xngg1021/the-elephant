"""Black-box acceptance: independent processes, no plugin, no installed kernel."""
import json
from pathlib import Path
import subprocess
import sys

ENTRY = Path(__file__).resolve().parents[1] / 'proto' / 'elephant_local.py'


def test_local_doctor(tmp_path):
    out = subprocess.run([sys.executable, '-ESB', ENTRY, 'doctor'], cwd=tmp_path,
                         capture_output=True, timeout=20)
    assert out.returncode == 0, out.stderr
    doc = json.loads(out.stdout)
    assert doc['frozen'] is False and doc['sqlite'] and doc['arch'] in ('x64', 'arm64')
    assert not list(tmp_path.iterdir())


def test_offline_lifecycle(tmp_path):
    assert ENTRY.is_file(), 'missing standalone entry point'
    root = tmp_path / '本地 tasks'

    def call(*args, code=0):
        out = subprocess.run([sys.executable, '-ESB', ENTRY, '--data', root, *args],
                             cwd=tmp_path, capture_output=True, timeout=30)
        assert out.returncode == code, out.stderr
        return json.loads(out.stdout)

    assert call('list') == []
    call('add', 'A', 'source', '检查材料')
    call('add', 'B', 'A', '交接')
    call('add', 'C', 'other', '独立')
    assert [x['ref'] for x in call('list')] == ['A', 'B', 'C']
    assert call('revoke', 'source', '输入修正')['affected'] == 2
    assert call('add', 'D', 'B', '过期', code=2)['error'] == 'revoked'
    assert [x['revoked'] for x in call('list')] == [True, True, False]
    assert call('add', 'C', 'other', 'duplicate', code=2)['error'] == 'invalid'
    assert call('list')[0]['text'] == '检查材料'
