"""Coordinate verification of the historical edition and the latest ledger tip."""
from pathlib import Path
import subprocess
import sys
from kernel.exports import git, locate, verify_ledger


def check_delivery(repo, revision, workspace):
    """Leave two disposable snapshots; only the historical one is rebuilt by CI."""
    tip = git(repo, 'rev-parse', '--verify', '--end-of-options', revision + '^{commit}').decode().strip()
    first = locate(repo, tip)  # No historical fallback for an unpublished tip.
    has_bundles = git(repo, 'ls-files', '--', 'bot/bundles.py')
    for name, commit in [('ledger', first), ('ledger-tip', tip)]:
        folder = workspace / name
        git(repo, '-c', 'core.autocrlf=false', 'worktree', 'add', '--detach', str(folder), commit)
        print(f'{name}: {commit}', flush=True)
        verify_ledger(folder)
        if has_bundles:
            subprocess.run([sys.executable, '-m', 'bot.bundles', str(folder / 'bot/receipts')], cwd=repo, check=True)


if __name__ == '__main__':
    check_delivery(Path.cwd(), sys.argv[1], Path(sys.argv[2]).resolve(strict=True))
