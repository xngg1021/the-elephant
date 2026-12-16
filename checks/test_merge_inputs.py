"""A byte-identical tip is not an alternative parent for a recorded merge."""
import subprocess

import pytest

from kernel.merge_receipt import binding


@pytest.mark.parametrize('change', ['none', 'base', 'candidate', 'order', 'tree', 'extra'])
def test_merge_identity(tmp_path, change):
    def git(*args):
        return subprocess.check_output(
            ['git', '-c', 'user.name=Test', '-c', 'user.email=t@example.invalid', *args],
            cwd=tmp_path, text=True).strip()

    git('init', '-q')
    empty = git('write-tree')
    base = git('commit-tree', empty, '-m', 'review base')
    (tmp_path / 'fix').write_bytes(b'candidate\n')
    git('add', 'fix')
    tree = git('write-tree')
    head = git('commit-tree', tree, '-p', base, '-m', 'fix')
    other = git('commit-tree', empty, '-p', base, '-m', 'unrelated refresh')
    parents = [base, head]
    if change == 'base':
        parents[0] = other
    elif change == 'candidate':
        parents[1] = git('commit-tree', tree, '-p', head, '-m', 'empty refresh')
    elif change == 'order':
        parents.reverse()
    elif change == 'extra':
        parents.append(other)
    merge = git('commit-tree', empty if change == 'tree' else tree,
                *(v for parent in parents for v in ('-p', parent)), '-m', 'merge')
    if change == 'none':
        assert binding(tmp_path, base, head, merge) == tree
    else:
        with pytest.raises(ValueError, match='parents or computed integration tree'):
            binding(tmp_path, base, head, merge)
