"""Replay the Watch restore and staging steps; isolate only the remote approval read."""
from contextlib import nullcontext
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import textwrap
from unittest.mock import patch


def step(workflow, name):
    # The reviewed Watch steps each consist of one Python heredoc. Reject drift.
    pattern = (r'^      - name: ' + re.escape(name) + r'\n'
               r'(?:        #[^\n]*\n)*        run: \|\n'
               r"          python3 - <<'PY'\n((?:          [^\n]*\n|\n)*?)          PY$")
    body, = re.findall(pattern, workflow, re.M)
    return compile(textwrap.dedent(body), name, 'exec')


def observe(tree, allow):
    workflow = (tree / '.github/workflows/backlog-watch.yml').read_text(encoding='utf-8')
    name = 'Restore state and batch-state from the ops-state ledger'
    restore = step(workflow, name if name in workflow else 'Restore batch-state from the ops-state ledger')
    sync = step(workflow, 'Sync ledger artifacts into the ops-state checkout')
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(tree / 'bot'))
    import backlog_watch as watch
    if Path(watch.__file__).resolve() != (tree / 'bot/backlog_watch.py').resolve():
        raise RuntimeError('watch module not from target tree')
    decision = b'{"processed":{"54572":{"status":"approved"}}}\n'
    base = b'{}\n'
    previous = Path.cwd()
    with tempfile.TemporaryDirectory() as tmp:
        os.chdir(tmp)
        try:
            bot = Path('bot')
            bot.mkdir()
            ledger = Path('_ops_state/bot')
            ledger.mkdir(parents=True)
            # Select the workflow's normal import branch without contacting an origin.
            Path('_ops_state/.git').mkdir()
            target = ledger / 'batch-state.json'
            target.write_bytes(base)
            (ledger / 'state.json').write_bytes(b'{}\n')
            exec(restore, {'__name__': '__main__'})
            local = bot / target.name
            if local.read_bytes() != base:
                raise RuntimeError('restore did not seed runner batch state')
            (local if allow else target).write_bytes(decision)
            if not (bot/'state.json').exists():
                (bot/'state.json').write_bytes(b'{}\n')  # historical cache hit
            remote = (patch.object(watch, 'remote_approval_ids', return_value=set())
                      if 'remote_approval_ids' in sync.co_names else nullcontext())
            with remote:
                exec(sync, {'__name__': '__main__'})
            return target.read_bytes() == decision
        finally:
            os.chdir(previous)


if __name__ == '__main__':
    repo, case, mode = sys.argv[1:]
    if case != 'batch-retry' or mode not in {'regression', 'deny', 'allow'}:
        raise SystemExit('expected REPO batch-retry {regression,deny,allow}')
    passed = observe(Path(repo).resolve(), mode == 'allow')
    print(json.dumps({'case': case, 'mode': mode, 'passed': passed}, sort_keys=True))
    raise SystemExit(int(not passed))
