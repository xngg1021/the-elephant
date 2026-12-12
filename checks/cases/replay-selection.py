"""Measure whether a mixed source change can borrow another fix's receipt."""
from pathlib import Path
import json
import runpy
import subprocess
import sys
import tempfile


def check(root, normal):
    lookup = runpy.run_path(str(root/'kernel/merge_receipt.py'))['lookup_cases']
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp)
        def git(*args):
            return subprocess.check_output(['git','-c','user.name=Fixture','-c',
                                            'user.email=fixture@example.invalid',*args], cwd=repo).decode().strip()
        git('init','-q')
        (repo/'kernel').mkdir()
        manifest = repo/'kernel/cases.json'
        manifest.write_bytes(b'{}')
        (repo/'kernel/probes.py').write_bytes(b'')
        git('add','.')
        git('commit','-qm','base')
        (repo/'one.py').write_bytes(b'x=1')
        manifest.write_text(json.dumps({'one':{'source':'one.py','finding':'sample'}}))
        if not normal:
            (repo/'two.py').write_bytes(b'y=1')
        git('add','.')
        git('commit','-qm','candidate')
        try:
            result = lookup(repo,'HEAD^','HEAD')
        except ValueError as error:
            return not normal and 'two.py' in str(error)
        return normal and set(result)=={'one'}


if __name__ == '__main__':
    root, case, mode = sys.argv[1:]
    passed = check(Path(root),mode=='allow')
    print(json.dumps({'case':case,'mode':mode,'passed':passed},sort_keys=True))
    raise SystemExit(0 if passed else 1)
