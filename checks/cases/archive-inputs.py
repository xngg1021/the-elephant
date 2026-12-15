"""Exercise the legacy resolver against a mutable ledger without starting ARK."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def observe(root, normal):
    entry = root / 'kernel/historical.sh'
    text = (entry if entry.exists() else root / 'kernel/run.sh').read_text(encoding='utf-8')
    start = 'SOURCE=' if '\nSOURCE=' in text else 'LEDGER='
    helpers = text[text.index(start):text.index('# --- evidence receipts')]
    anchor = 'b34eed2717e17fbf51e87968af1ac65c4b917c0e'
    with tempfile.TemporaryDirectory() as tmp:
        file = Path(tmp) / 'STRATEGY.md'
        file.write_text('unpublished working copy', encoding='utf-8')
        command = 'set -eu\nROOT=$PWD\nLEDGER=$PWD\n' + helpers + '\nresolve STRATEGY.md\n'
        def resolve():
            return subprocess.check_output(['sh', '-c', command], cwd=tmp, text=True).strip()
        first = resolve()
        if not normal:
            file.unlink()
        return first == resolve() == anchor + ':STRATEGY.md'


if __name__ == '__main__':
    repo, case, mode = sys.argv[1:]
    passed = observe(Path(repo), mode == 'allow')
    print(json.dumps(dict(case=case, mode=mode, passed=passed), sort_keys=True))
    raise SystemExit(int(not passed))
