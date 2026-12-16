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
        if not first == resolve() == anchor + ':STRATEGY.md':
            return False

        # Observe the arguments sent to ARK, including the expanded artifact loop.
        capture = r'''
sha() { :; }
ark() {
  case "$2:$4" in
    register-artifact:bot-card|register-artifact:bot-digest|add-claim:S22|add-claim:S23|record-decision:d21)
      printf '%s\0' "$@"; printf '\n';;
  esac
}
'''
        body = text[text.index('# --- byte-pinned'):text.index('# --- export + validate')]
        # Keep the historical script out of Windows command-line quoting.
        script = ('ROOT=$PWD\n' + helpers + capture + body).encode('utf-8')
        rows = subprocess.check_output(['sh', '-e'], input=script, cwd=tmp).decode('utf-8').splitlines()
        records = {}
        for row in rows:
            args = row.rstrip('\0').split('\0')
            records[args[3]] = dict(zip(args[::2], args[1::2]))
        if normal:
            path = 'bot/outbox/latest.json'
            return (records['S22']['--artifact-id'] == 'bot-digest'
                    and records['S22']['--locator'] == path
                    and records['bot-digest']['--locator'] == anchor + ':' + path)
        path = 'bot/receipts/digest-d48e6aabcde8-card.json'
        claim = records.get('S23', {})
        rationale = records.get('d21', {}).get('--rationale', '')
        return (records.get('bot-card', {}).get('--locator') == anchor + ':' + path
                and claim.get('--locator') == path and claim.get('--artifact-id') == 'bot-card'
                and all('d48e6aabcde8' in s and '40/40' in s
                        for s in (claim.get('--text', ''), rationale))
                and 'each digest' not in rationale.lower())


if __name__ == '__main__':
    repo, case, mode = sys.argv[1:]
    passed = observe(Path(repo), mode == 'allow')
    print(json.dumps(dict(case=case, mode=mode, passed=passed), sort_keys=True))
    raise SystemExit(int(not passed))
