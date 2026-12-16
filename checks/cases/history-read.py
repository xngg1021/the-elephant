"""Exercise the actual Git reader on two binary-framed pairs in a disposable repo."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

root, case, mode = sys.argv[1:]
sys.path.insert(0, root)
from kernel import exports

for variable in list(os.environ):
    if variable.startswith('GIT_') and variable not in ('GIT_CONFIG_NOSYSTEM', 'GIT_CONFIG_GLOBAL', 'GIT_ALLOW_PROTOCOL'):
        os.environ.pop(variable)
with tempfile.TemporaryDirectory() as temp:
    repo = Path(temp)
    subprocess.run(['git', 'init', '-q', str(repo)], check=True)
    for key in ('a', 'b'):
        for suffix in (exports.ark.GRAPH, exports.ark.DECISIONS):
            (repo / (key + suffix)).write_bytes(json.dumps(key + suffix).encode() + b'\n')
    subprocess.run(['git', '-C', temp, 'add', '.'], check=True, capture_output=True)
    tree = subprocess.check_output(['git', '-C', temp, 'write-tree']).decode().strip()
    seen = []
    api = SimpleNamespace(validate_decision_ledger_semantics=lambda doc: seen.append(doc) or [])
    with patch.object(exports.ark, 'graph_errors', lambda doc: seen.append(doc) or []), \
            patch.object(exports.ark, 'ark_api', lambda: api), redirect_stdout(io.StringIO()), \
            patch.object(subprocess, 'check_output', wraps=subprocess.check_output) as run:
        assert exports.audit_originals(repo, tree) == 0
    assert sorted(seen) == sorted(f.name for f in repo.glob('*.json'))
    reads = [c.args[0] for c in run.call_args_list if 'cat-file' in c.args[0]]
passed = mode == 'allow' or (len(reads) == 1 and '--batch' in reads[0])
print(json.dumps(dict(case=case, mode=mode, passed=passed), sort_keys=True))
raise SystemExit(int(not passed))
