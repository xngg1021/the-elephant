"""Guard operation counts and allocation bounds, never the wall clock."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import tracemalloc


def budget(folder, n):
    from fams.retrieval import read_budget
    path = folder/'source'
    data = b'x' * n
    path.write_bytes(data)
    expected = hashlib.sha256(data).hexdigest()[:12]
    tracemalloc.start()
    try:
        result = read_budget(path, 1, 128)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    return (peak < 2*1024*1024 and result['sha12'] == expected and result['total'] == n
            and result['text'] == 'x'*128 and result['next_cursor'] == 129)


if __name__ == '__main__':
    root, case, mode = sys.argv[1:]
    sys.path.insert(0, str(Path(root).resolve()/'proto'))
    tiny = mode == 'allow'
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        passed = budget(folder, 1024 if tiny else 4*1024*1024)
    print(json.dumps(dict(case=case, mode=mode, passed=passed), sort_keys=True))
    raise SystemExit(int(not passed))
