"""A record is a snapshot, not a live reference to a caller's mutable data."""
import json
from pathlib import Path
import sys


def observe(root, allow):
    sys.path.insert(0, str(root / 'proto'))
    from fams.derived import DerivedRegistry

    registry = DerivedRegistry()
    note = {'entries': [{'value': 1}]}
    receipt = registry.register('child', 'summary', 'root', note=note)
    views = [note, receipt['note'], registry.rows()[0]['note'],
             registry.rows_for('root')[0]['note']]
    if not allow:
        for index, view in enumerate(views, 2):
            view['entries'][0]['value'] = index
    return registry.rows()[0]['note'] == {'entries': [{'value': 1}]}


if __name__ == '__main__':
    repo, case, mode = sys.argv[1:]
    passed = observe(Path(repo).resolve(), mode == 'allow')
    print(json.dumps(dict(case=case, mode=mode, passed=passed), sort_keys=True))
    raise SystemExit(int(not passed))
