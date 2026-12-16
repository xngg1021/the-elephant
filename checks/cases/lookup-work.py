"""Compare exact candidates and count SQLite work, independent of CPU speed."""
import json
from pathlib import Path
import sys

root, case, mode = sys.argv[1:]
sys.path.insert(0, str(Path(root) / 'proto'))
from fams.index import FailureIndex

idx = FailureIndex()
for i in range(512):
    idx.add(f'parser code{i}', 'repair', 'owner', str(i))
idx.add('parser  code511', 'different', 'owner', 'alias')
assert [r['ref'] for r in idx.lookup('parser code511')] == ['511']
steps = []
idx.db.set_progress_handler(lambda: steps.append(1), 100)
assert not idx.lookup('absent')
idx.db.set_progress_handler(None, 0)
statements = []
idx.db.set_trace_callback(statements.append)
rows = idx.search('parser', 2, is_excluded=lambda r: int(r['ref']) < 510)
assert [r['ref'] for r in rows] == ['510', '511']
idx.db.set_trace_callback(None)
# Direct connection writes can bypass dedup_keys. Preserve signed row IDs.
for n in (-(1 << 63), -7, 0, (1 << 63) - 1):
    idx.db.execute('INSERT INTO failures(rowid,signature,fix,owner,ref) VALUES (?,?,?,?,?)',
                   (n, 'raw', 'fix', 'owner', str(n)))
expected = idx.search('raw', 4)
assert len(expected) == 4 and idx.lookup('raw') == expected
assert idx.search('raw', 4, is_excluded=lambda _: False) == expected
idx.db.close()
other = FailureIndex()
db = other.db


def insert_without_key(sql):
    if sql.startswith('INSERT INTO dedup_keys'):
        db.execute("INSERT INTO failures(signature, ref) VALUES ('manual', 'external')")


db.set_trace_callback(insert_without_key)
other.add('managed', 'repair', 'owner', 'internal')
assert [r['ref'] for r in other.lookup('manual')] == ['external']
db.close()
passed = mode == 'allow' or (len(steps) < 10 and not any(' OFFSET ' in s.upper() for s in statements))
print(json.dumps(dict(case=case, mode=mode, passed=passed), sort_keys=True))
raise SystemExit(int(not passed))
