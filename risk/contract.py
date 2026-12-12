"""PR checks on Git objects. No branch or checkout is modified."""
import ast
import os
from pathlib import Path
import re
import subprocess as sp
import tempfile

UPSTREAM = 'https://github.com/c0wb0yp0tat0/the-elephant.git'
LICENSE = '4371b359617bab7818ef060e58a9e5a257d16563'
PLUGIN = 'conversions/54572-fuzzy-guard/'


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def git(*args, **kw):
    return sp.check_output(['git', *args], **kw).decode().strip()


def check_heads(expected, actual):
    require(actual == expected, 'missing or moved ref; refresh the reviewed inputs')


def live():
    refs = {'refs/heads/ops-state': os.environ['OPS'], 'refs/heads/fix/kaizen-iter29': os.environ['BASE']}
    rows = git('ls-remote', UPSTREAM, *refs).splitlines()
    check_heads(refs, {ref: sha for sha, ref in (row.split() for row in rows)})
    print('LIVE_TARGETS', refs)


def check_line(line):
    pattern = (r'[\w.+-]+@[\w.-]+\.[a-zA-Z]+|/(?:Users|home)/(?!runner/work/)|'
               r'(?:gh[pousr]_|github_pat_|sk-)[a-zA-Z0-9_-]{16,}|BEGIN [A-Z ]*PRIVATE KEY')
    require(not re.search(pattern, line), 'review added line before publishing')


def check_text(data):
    require(b'\r' not in data and not data.startswith(b'\xef\xbb\xbf'), 'unexpected CR or BOM')
    return data.decode('utf-8')


def check_source(src):
    for call in ast.walk(ast.parse(src)):
        if not isinstance(call, ast.Call):
            continue
        fn = call.func
        if any(k.arg == 'encoding' for k in call.keywords):
            continue
        if isinstance(fn, ast.Attribute) and fn.attr in ('read_text', 'write_text'):
            raise ValueError('implicit path encoding')
        if isinstance(fn, ast.Name) and fn.id == 'open':
            require(len(call.args) > 1 and isinstance(call.args[1], ast.Constant)
                    and isinstance(call.args[1].value, str) and 'b' in call.args[1].value,
                    'implicit open encoding')


def require_scope(names):
    allowed = {'kernel/probes.py', 'kernel/cases.json', 'kernel/receipts.json'}
    require(all(n.startswith(PLUGIN) or n in allowed for n in names), 'unexpected guard scope')


def check_delta(a, b):
    git('diff', '--check', a, b)
    require(git('rev-parse', b + ':LICENSE') == LICENSE, 'license bytes changed')
    paths = git('diff', '--name-only', a, b).splitlines()
    for name in paths:
        src = check_text(sp.check_output(['git', 'show', b + ':' + name]))
        if name.endswith('.py') and not Path(name).name.startswith('test_'):
            check_source(src)
    for line in git('diff', '-U0', a, b).splitlines():
        if line.startswith('+') and not line.startswith('+++ b/'):
            check_line(line[1:])
    print('DELTA', a, b, len(paths))
    return paths


def rehearsal():
    ops, base, ledger, engine, joint = (os.environ[k] for k in ('OPS', 'BASE', 'LEDGER', 'ENGINE', 'JOINT'))
    require(git('show', joint, '-s', '--format=%P') == engine, 'not a single guard commit')
    for rev in (engine, joint):
        require(git('show', rev + ':kernel/ledger-ref.txt') == ledger, 'ledger mismatch')
    require(not git('diff', '--name-only', ops, ledger, '--', 'bot', '.github'), 'ledger scope')
    require('archive/ark-3.1.0-edition-1.sha256.txt' in git('show', ledger + ':NAVIGATION.md'), 'navigation')
    require('overlapping' in git('show', joint + ':' + PLUGIN + 'plugin.yaml'), 'guard documentation')
    for a, b in ((ops, ledger), (base, engine), (engine, joint)):
        git('merge-base', '--is-ancestor', a, b)
        require(git('merge-tree', '--write-tree', a, b) == git('rev-parse', b + '^{tree}'), 'merge drift')
        paths = check_delta(a, b)
        if b == joint:
            require_scope(paths)
    tree = git('rev-parse', joint + '^{tree}')
    require(git('merge-tree', '--write-tree', base, joint) == tree, 'joint tree')
    def trial(rev, *parents):
        return git('-c', 'user.name=CI', '-c', 'user.email=ci@example.invalid', 'commit-tree',
                   git('rev-parse', rev + '^{tree}'), '-p', base, *parents, '-m', 'Local rehearsal only')
    merged = trial(engine, '-p', engine)
    require(git('merge-tree', '--write-tree', merged, joint) == tree, 'guard after watcher')
    print('MERGE_COMMIT_OK', merged, joint, tree)
    # A squash has no engine ancestor. Check a single-commit transplant instead.
    squash = trial(engine)
    result = sp.run(['git', 'merge-tree', '--write-tree', '--name-only', squash, joint], capture_output=True, text=True)
    require(result.returncode in (0, 1), 'squash merge probe failed')
    print('SQUASH_DIRECT', result.returncode, result.stdout.split('\n\n')[0].splitlines()[1:])
    patch = sp.check_output(['git', 'diff', '--binary', engine, joint])
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(tmp) / 'index'))
        git('read-tree', squash, env=env)
        git('apply', '--cached', '--whitespace=error', '-', input=patch, env=env)
        require(git('write-tree', env=env) == tree, 'single-commit transplant drift')
    print('SQUASH_DELTA_OK', tree)
    return merged


if __name__ == '__main__':
    live()
    rehearsal()
