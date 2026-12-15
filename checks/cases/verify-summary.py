"""Exercise the actual CI summary step. Missing instruments warn and never claim a pass."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import textwrap


def observe(root, normal):
    workflow = (root/'.github/workflows/backlog-watch.yml').read_text(encoding='utf-8')
    section = workflow.split('      - name: Summarize verification instruments\n')
    if len(section) == 1:
        # Old CI copied receipts to an artifact without surfacing the result.
        if 'cp /tmp/verify-receipts.json /tmp/verify-bundle/verify-receipts.json' not in workflow:
            raise ValueError('unknown verification workflow')
        return False
    _, body = section
    code, = re.findall(r"""python3 - "\$RECEIPTS_FILE" <<'PY'\n(.*?)^          PY$""", body, re.S | re.M)
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder)/'receipts.json'
        summary = Path(folder)/'summary'
        rows = {'proto':{'exit':0}, 'read-restore':{'exit':0}, 'wasi-case-table':{'exit':0}}
        if not normal:
            del rows['wasi-case-table']
            rows['read-restore']['exit'] = 2
        path.write_text(json.dumps(rows), encoding='utf-8')
        proc = subprocess.run([sys.executable,'-I','-',str(path)], input=textwrap.dedent(code),
                              capture_output=True, text=True, check=True,
                              env=dict(os.environ, GITHUB_STEP_SUMMARY=str(summary)))
        if proc.stderr:
            raise ValueError(proc.stderr)
        text = summary.read_text(encoding='utf-8')
        expected = {'proto': 'passed', 'read-restore': 'passed', 'wasi-case-table': 'passed'}
        if not normal:
            expected.update({'read-restore': 'failed (exit 2)', 'wasi-case-table': 'unavailable or invalid'})
        warnings = [f'::warning::Verification instrument {name} {value}; inspect the verify-receipts artifact.'
                    for name, value in expected.items() if value != 'passed']
        return (text.splitlines() == ['## Verification instruments', ''] +
                [f'- {name}: {value}' for name, value in expected.items()]
                and proc.stdout.splitlines() == warnings)


if __name__ == '__main__':
    repo, case, mode = sys.argv[1:]
    passed = observe(Path(repo), mode == 'allow')
    print(json.dumps(dict(case=case, mode=mode, passed=passed), sort_keys=True))
    raise SystemExit(int(not passed))
