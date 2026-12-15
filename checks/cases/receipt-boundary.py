"""A changed source is not permission to silently drop its pin."""
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile


def observe(tree, normal):
    check = runpy.run_path(str(tree/'kernel/merge_receipt.py'))['check_pin_delta']
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        def git(*args):
            subprocess.check_output(['git','-c','user.name=Fixture','-c','user.email=f@example.invalid',
                                     *args], cwd=root, stderr=subprocess.PIPE)
        git('init','-q')
        for data in (b'old', b'new'):
            (root/'code').write_bytes(data)
            row = sha256(data).hexdigest()+'  code\n'
            (root/'pins').write_bytes(row.encode() if normal or data==b'old' else b'')
            git('add','.')
            git('commit','-qm','fixture')
        try:
            check(root, 'HEAD^', 'HEAD', 'pins', {'code'})
        except ValueError as error:
            return not normal and 'removed pin' in str(error)
        return normal


if __name__ == '__main__':
    repo, case, mode = sys.argv[1:]
    passed = observe(Path(repo), mode == 'allow')
    print(json.dumps(dict(case=case, mode=mode, passed=passed), sort_keys=True))
    raise SystemExit(int(not passed))
