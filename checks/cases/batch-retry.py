"""Exercise the actual workflow's staging script on a newer local ledger snapshot."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap


def preserved(root, normal):
    wf = (root/'.github/workflows/backlog-watch.yml').read_text(encoding='utf-8')
    block = wf.split('name: Sync ledger artifacts', 1)[1].split("<<'PY'\n", 1)[1]
    code = textwrap.dedent(block.split('\n          PY', 1)[0])
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp)
        ledger = repo/'_ops_state/bot'
        ledger.mkdir(parents=True)
        (repo/'bot').mkdir()
        (repo/'bot/state.json').write_bytes(b'{}')
        (repo/'.batch-state-base').write_bytes(b'{}')
        (repo/'bot/batch-state.json').write_bytes(b'{"fresh":true}' if normal else b'{}')
        target = ledger/'batch-state.json'
        target.write_bytes(b'{}' if normal else b'{"newer":true}')
        subprocess.run([sys.executable,'-c',code],cwd=repo,check=True,
                       env=dict(os.environ,PYTHONPATH=str(root/'bot')))
        return json.loads(target.read_bytes()) == ({'fresh':True} if normal else {'newer':True})


if __name__ == '__main__':
    repo, case, mode = sys.argv[1:]
    passed = preserved(Path(repo).resolve(), mode == 'allow')
    print(json.dumps({'case':case, 'mode':mode, 'passed':passed}, sort_keys=True))
    raise SystemExit(0 if passed else 1)
