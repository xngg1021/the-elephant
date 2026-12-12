"""Check sibling order, exact review scope and Git trees for both merge methods."""
from itertools import permutations
import os
from contract import check_delta, git, require

BASE = os.environ['BASE']
EXTRA = {'pins': 'bot/test_kernel_pins.py', 'replay': '.github/workflows/replay.yml',
         'native': '.github/workflows/portable.yml'}
SHARED = {'kernel/engine-manifest.txt', 'kernel/receipts.json'}


def combine(left, right, squash=False):
    tree = git('merge-tree', '--write-tree', left, right)
    parents = ['-p', left] if squash else ['-p', left, '-p', right]
    return git('-c', 'user.name=CI', '-c', 'user.email=ci@example.invalid',
               'commit-tree', tree, *parents, '-m', 'Local tree rehearsal'), tree


def integrate(start, order, squash):
    tip = start
    for rev in order:
        tip, _ = combine(tip, rev, squash)
    return tip


def siblings():
    heads = {key: os.environ[key.upper()] for key in EXTRA}
    for name, rev in heads.items():
        require(git('show', '-s', '--format=%P', rev) == BASE, name)
        require(set(check_delta(BASE, rev)) == SHARED | {EXTRA[name]}, 'scope')
        git('worktree', 'add', '-q', '--detach', 'check-' + name, rev)
    bundle = integrate(BASE, heads.values(), False)
    targets = ('BASE', 'ENGINE', 'JOINT') if os.environ['LABEL'] == 'ubuntu-24.04' else ()
    for target in targets:
        start = os.environ[target]
        tree = git('merge-tree', '--write-tree', bundle, start)
        for squash in (False, True):
            for order in permutations(heads.values()):
                left = integrate(start, order, squash)
                require(git('rev-parse', left + '^{tree}') == tree, 'order-dependent tree')
        require(set(git('diff', '--name-only', start, tree).splitlines()) == SHARED | set(EXTRA.values()), 'combined scope')
        print('SIBLING_ORDERS', target, tree, 'merge=6 squash=6')
    full, tree = combine(os.environ['JOINT'], bundle)
    require(tree == os.environ['EXPECTED_TREE'], 'new integration tree')
    git('worktree', 'add', '-q', '--detach', 'combined', full)


if __name__ == '__main__':
    siblings()
