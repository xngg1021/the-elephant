"""The launcher must load source history without third-party packages."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def observe(root, allow):
    entry = root/'proto/elephant_local.py'
    with tempfile.TemporaryDirectory() as work:
        if allow:
            result = subprocess.run([sys.executable, '-ESB', '-c',
                                     'from fams.derived import DerivedRegistry; print(DerivedRegistry().rows())'],
                                    cwd=root/'proto', capture_output=True)
            return result.returncode == 0 and result.stdout.strip() == b'[]'
        if not entry.is_file():
            return False
        result = subprocess.run([sys.executable, '-ESB', entry, '--data', work, 'list'],
                                cwd=work, capture_output=True)
        return result.returncode == 0 and json.loads(result.stdout) == []


if __name__ == '__main__':
    repo, case, mode = sys.argv[1:]
    passed = observe(Path(repo).resolve(), mode == 'allow')
    print(json.dumps(dict(case=case, mode=mode, passed=passed), sort_keys=True))
    raise SystemExit(int(not passed))
