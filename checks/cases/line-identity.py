"""Only a change in the stack location may reuse the first repair."""
import json
from pathlib import Path
import sys


def observe(root, allow):
    sys.path.insert(0, str(root / 'proto'))
    from fams.index import FailureIndex

    index = FailureIndex()
    original = 'ValueError: production line 12 stopped at job.py:4'
    index.add(original, 'repair 12', 'local', 'L12')
    moved = original.replace(':4', ':9')
    if [r['ref'] for r in index.search(moved)] != ['L12']:
        return False
    return allow or not index.search(moved.replace('12', '33'))


if __name__ == '__main__':
    repo, case, mode = sys.argv[1:]
    passed = observe(Path(repo).resolve(), mode == 'allow')
    print(json.dumps(dict(case=case, mode=mode, passed=passed), sort_keys=True))
    raise SystemExit(int(not passed))
