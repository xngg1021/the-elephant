"""Both pytest naming conventions count; changing production code still needs a case."""
import json
from pathlib import Path
import runpy
import sys
from unittest.mock import patch


def observe(root, normal):
    classify = runpy.run_path(str(root/'kernel/merge_receipt.py'))['classify']
    name = 'proto/test_sample.py' if normal else 'proto/sample_test.py'

    def status(paths):
        def git(repo, op, *args):
            if op == 'diff':
                return ('\0'.join(paths) + '\0').encode()
            if op == 'ls-tree':
                return b'100644 blob'
            raise AssertionError(op)
        with patch.dict(classify.__globals__, git=git, transition=lambda *a: None,
                        inventory=lambda *a: {}, inventory_move=lambda *a: set()):
            try:
                return classify(root, 'base', 'merged')[1]
            except ValueError as exc:
                if 'uncovered paths' not in str(exc):
                    raise
                return 'uncovered'
    return status([name]) == 'test-only' and status([name, 'proto/fams/guard.py']) == 'uncovered'


if __name__ == '__main__':
    root, case, mode = sys.argv[1:]
    passed = observe(Path(root), mode == 'allow')
    print(json.dumps(dict(case=case, mode=mode, passed=passed), sort_keys=True))
    raise SystemExit(int(not passed))
