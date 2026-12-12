"""Run each candidate independently, and fail on skips or missing tests."""
from pathlib import Path
import json
import os
import subprocess as sp
import sys
import xml.etree.ElementTree as ET
from campaign import git, digest, require, identity, check_suite, checkout, LICENSE


def suite(name):
    root = Path(name)
    meta: dict = identity()
    head = git(root, 'rev-parse', 'HEAD')
    require(head == os.environ[name.upper()], 'wrong test revision')
    require(digest((root / 'LICENSE').read_bytes()) == LICENSE, 'license drift')
    args = ['proto', 'conversions/54572-fuzzy-guard']
    required = set()
    full = meta['cell'] in {'ubuntu-24.04-3.12', 'ubuntu-24.04-arm-3.12'}
    if name == 'ledger':
        checkout(root)
        args += ['bot', 'kernel/test_check_40_8_map.py', '-c', '../native/ledger.ini', '--rootdir=.']
        count = 44
    else:
        require((root / 'kernel/ledger-ref.txt').read_text(encoding='utf-8').strip() == os.environ['LEDGER'], 'pin')
        sp.run([sys.executable, '-I', '../check_pins.py'], cwd=root, check=True)
        required.update(['test_fg05_portable_git', 'test_fg05_shell_transport', 'test_fg05_localized_stderr',
                         'test_real_hermes_end_to_end_patch_execution', 'test_real_hermes_validate_plugin_dir'])
        if full:
            args += ['bot', 'kernel/test_exports.py']
            required.add('test_bad_edition_pin_does_not_publish')
        if name == 'joint':
            required.add('test_fg03_replacement_prefixes_checked_once')
            count = 336 if full else 121
        else:
            count = 310 if full else 97
    report = Path(name + '.xml').resolve()
    home = Path('home-' + name).resolve()
    home.mkdir()
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home), HERMES_HOME=str(home/'hermes'),
               KVNLOO_PLUGIN_CORE=str(Path('chain/memory-chain').resolve()), HERMES_AGENT_ROOT=str(Path('host').resolve()))
    cmd = [sys.executable, '-m', 'pytest', '--strict-markers', '-q', '--tb=short', '-p', 'no:cacheprovider',
           *args, '--junitxml=' + str(report)]
    r = sp.run(cmd, cwd=root, env=env)
    tests = ET.parse(report).findall('.//testcase')
    names = [t.attrib['name'] for t in tests]
    issues = [(t.attrib['name'], node.tag) for t in tests for node in t if node.tag in ('failure', 'error', 'skipped')]
    meta.update(suite=name, head=head, tree=git(root, 'rev-parse', 'HEAD^{tree}'), count=len(names),
                issues=issues, rc=r.returncode, scope=args, cases=digest(json.dumps(sorted(names)).encode()))
    print('SUITE', json.dumps(meta), flush=True)
    check_suite(r.returncode, issues, names, count, required)
    require(not git(root, 'diff', '--name-only', 'HEAD'), 'tracked edits')
    if name != 'ledger':
        sp.run([sys.executable, '-I', '../check_pins.py'], cwd=root, check=True)


if __name__ == '__main__':
    suite(sys.argv[1])
