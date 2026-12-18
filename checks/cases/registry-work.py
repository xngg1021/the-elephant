"""Guard operation counts and allocation bounds, never the wall clock."""
import json
from pathlib import Path
import sqlite3
import sys
import tempfile


def chain(folder, n):
    from fams.authority import Tombstones
    from fams.derived import DerivedRegistry
    authority = Tombstones(folder/'log')
    reg = DerivedRegistry(authority)
    for i in range(n):
        reg.register(str(i), 'summary', str(i - 1))
    original = sqlite3.connect
    steps = 0

    def tick():
        nonlocal steps
        steps += 100
        return 0

    def counted(*args, **kwargs):
        db = original(*args, **kwargs)
        db.set_progress_handler(tick, 100)
        return db

    sqlite3.connect = counted
    try:
        rows = reg.rows()
    finally:
        sqlite3.connect = original
    return [r['ref'] for r in rows] == list(map(str, range(n))) and steps < 500*n


def sweep(n):
    from fams.derived import DerivedRegistry

    class CountedRows(list):
        visits = 0

        def __iter__(self):
            for row in super().__iter__():
                self.visits += 1
                yield row

    reg = DerivedRegistry()
    for i in range(n):
        reg.register(str(i), 'summary', 'root')
    rows = reg._rows = CountedRows(reg._rows)
    return reg.sweep('root') == n and rows.visits <= 8*n


if __name__ == '__main__':
    root, case, mode = sys.argv[1:]
    sys.path.insert(0, str(Path(root).resolve()/'proto'))
    tiny = mode == 'allow'
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        passed = all((chain(folder, 4 if tiny else 128), sweep(4 if tiny else 256)))
    print(json.dumps(dict(case=case, mode=mode, passed=passed), sort_keys=True))
    raise SystemExit(int(not passed))
