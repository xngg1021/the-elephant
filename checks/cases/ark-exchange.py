"""Check that the full-suite CI retains the pinned edition and exercises its peer."""
import json
from pathlib import Path
import sys


def observe(root, normal):
    workflow = (root/'.github/workflows/tests.yml').read_text(encoding='utf-8')
    current = ('academic-research-kernel==3.1.0' in (root/'requirements.txt').read_text()
               and 'python -I checks/full_suite.py' in workflow)
    if normal or not current:
        return current
    exchange = root/'.github/workflows/ark-exchange.yml'
    if not exchange.is_file():
        return False
    workflow = exchange.read_text(encoding='utf-8')
    return all(token in workflow for token in (
        'academic-research-kernel==3.2.0', 'checks/test_ark_interop.py',
        'read 3.1.0', 'read 3.2.0', 'write 3.1.0', 'write 3.2.0', 'bot/test_exports.py'))


if __name__ == '__main__':
    root, case, mode = sys.argv[1:]
    passed = observe(Path(root), mode == 'allow')
    print(json.dumps(dict(case=case, mode=mode, passed=passed), sort_keys=True))
    raise SystemExit(int(not passed))
