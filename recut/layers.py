"""Static first-party Python dependency check. CI orchestration is reported separately."""
import ast
import json
from pathlib import Path
import subprocess as sp
import sys


def tier(path):
    if path.startswith('checks/') or path.startswith('bot/test_') or path == 'bot/conftest.py':
        return 0
    if path.startswith('proto/') or path.endswith('/fuzzy_guard_core.py'):
        return 1
    if path.startswith('kernel/'):
        return 2
    if path.startswith('conversions/'):
        return 3
    if path.startswith('bot/'):
        return 4
    if path == 'render_site.py':
        return 5
    raise ValueError('unclassified module '+path)


def audit(root):
    files = sp.check_output(['git', '-C', root, 'ls-files', '--', '*.py']).decode().splitlines()
    index = {Path(p).stem:p for p in files if Path(p).stem != '__init__'}
    deps = set()
    for name in files:
        t = tier(name)
        if not t:
            continue
        tree = ast.parse((root/name).read_bytes())
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            if isinstance(node, ast.ImportFrom):
                names = [node.module] if node.module else [a.name for a in node.names]
                if node.module in ('bot', 'kernel', 'fams'):
                    names.extend(a.name for a in node.names)
            for mod in names:
                target = index.get(mod.split('.')[-1])
                if mod.split('.')[0] in {'chain_core','tools','terminal_backends','hermes_cli'}:
                    deps.add((t,3,name,mod))
                elif target and name != target:
                    deps.add((t,tier(target),name,target))
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if name.endswith('fuzzy_guard_core.py') and node.value in ('block_anchor','context_aware'):
                    deps.add((1,3,name,'host strategy'))
                if t == 2 and node.value.startswith('bot/'):
                    deps.add((2,4,name,'bot path'))
                if t == 4 and node.value.startswith('PROCESS-MAP-'):
                    deps.add((4,5,name,'process map location'))
    mat = [[0]*5 for _ in range(5)]
    for i,j,_,_ in deps:
        if j:
            mat[i-1][j-1] += 1
    return dict(matrix=mat, files=len(files), outside=sum(not tier(p) for p in files),
                reverse=sorted(d for d in deps if d[0]<d[1] or not d[1]))


if __name__ == '__main__':
    info = audit(Path(sys.argv[1]))
    print('LAYER_CHECK', json.dumps(info))
    if info['reverse']:
        sys.exit(1)
