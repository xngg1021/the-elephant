"""The aggregate must reject a unanimous incorrect total, not just a disagreement."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import runpy
import sys
import tempfile


def observe(root, allow):
    implementation = root/'checks/native_matrix.py'
    if not implementation.exists():
        # Before the matrix verifier, the only gate was the full job's result.
        workflow = (root/'.github/workflows/tests.yml').read_text(encoding='utf-8')
        if 'needs.full.result' not in workflow:
            raise ValueError('unexpected baseline')
        return allow
    api = runpy.run_path(str(implementation))
    counts = api['reviewed_counts']()
    if allow:
        return counts[0] > 0 and counts[1] > 0
    with tempfile.TemporaryDirectory() as work:
        for target in api['TARGETS']:
            directory = Path(work) / ('suite-' + target)
            directory.mkdir()
            row = dict(head='1'*40, tree='2'*40, target=target, count=1, modules=1, cases='a'*64, ids=[])
            (directory/'suite.json').write_text(json.dumps(row), encoding='utf-8')
        try:
            with redirect_stdout(StringIO()):
                api['verify_matrix'](Path(work), '1'*40, '2'*40)
        except ValueError as exc:
            return 'counts' in str(exc)
        return False


if __name__ == '__main__':
    repo, case, mode = sys.argv[1:]
    passed = observe(Path(repo).resolve(), mode == 'allow')
    print(json.dumps(dict(case=case, mode=mode, passed=passed), sort_keys=True))
    raise SystemExit(int(not passed))
