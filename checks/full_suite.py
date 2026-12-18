"""Run every tracked pytest module from the selected tree. Missing tests are fatal."""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET


def check(rows, modules):
    ids = sorted((r.attrib['classname'], r.attrib['name']) for r in rows)
    if not ids or len(ids) != len(set(ids)) or any(len(row) for row in rows):
        raise ValueError('empty, duplicate, failed or skipped tests')
    counts = Counter(i[0] for i in ids)
    if dict(counts) != modules:
        raise ValueError(f'per-module test counts differ: {dict(counts)} != {modules}')
    return ids


def git(*args):
    return subprocess.check_output(['git', *args]).decode('utf-8').strip()


def git_bash(git_exe, env):
    roots = []
    if git_exe:
        root = Path(git_exe).resolve().parent.parent
        roots.append(root)
        if root.name.lower() in ('mingw64', 'mingw32', 'clangarm64', 'ucrt64', 'usr'):
            roots.append(root.parent)
    lookup = {name.upper():value for name,value in env.items()}
    roots.extend(Path(lookup[k])/'Git' for k in ('PROGRAMW6432','PROGRAMFILES','PROGRAMFILES(X86)') if lookup.get(k))
    for root in roots:
        for shell in (root/'bin/bash.exe', root/'usr/bin/bash.exe'):
            if shell.is_file() and (root/'usr/bin/sh.exe').is_file():
                return root, shell
    raise RuntimeError(f'Git for Windows Bash required (git={git_exe}, roots={roots})')


def suite_environment(home):
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home), HERMES_HOME=str(home/'hermes'),
               PYTHONDONTWRITEBYTECODE='1', PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', PYTHONUTF8='1',
               GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_COUNT='2', GIT_CONFIG_KEY_0='core.autocrlf',
               GIT_CONFIG_VALUE_0='false', GIT_CONFIG_KEY_1='core.longpaths', GIT_CONFIG_VALUE_1='true',
               GIT_TERMINAL_PROMPT='0', GIT_ALLOW_PROTOCOL='file')
    env.pop('PYTEST_ADDOPTS', None)
    for name, path, sha in (
        ('HERMES_AGENT_ROOT', '.', 'a97930ecec60363a236a436391b7092df86aee40'),
        ('KVNLOO_PLUGIN_CORE', '..', '54225890294f35b7a5c9e13372a192929689a9de'),
    ):
        directory = Path(env[name]).resolve(strict=True)
        if git('-C', str(directory/path), 'rev-parse', 'HEAD') != sha:
            raise RuntimeError(f'wrong dependency: {name}')
        env[name] = str(directory)
    paths = [str(Path(sys.executable).parent)]
    if os.name == 'nt':
        git_root, shell = git_bash(shutil.which('git.exe'), env)
        env['GIT_BASH_EXE'] = str(shell)
        print('GIT_BASH', shell, flush=True)
        # The workflow snippets use python3, not Windows Store aliases.
        shim = home/'python3'
        shim.write_bytes(b'#!/bin/sh\nexec python "$@"\n')
        paths.extend([str(home), str(git_root/'bin'), str(git_root/'usr/bin')])
    env['PATH'] = os.pathsep.join([*paths, env['PATH']])
    return env


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--expected', type=int)
    args = parser.parse_args()
    if sys.flags.optimize:
        raise RuntimeError('assertions must be enabled')
    tracked = set(git('ls-files','-z').rstrip('\0').split('\0'))
    paths = sorted(p for p in tracked if Path(p).match('test_*.py') or Path(p).match('*_test.py'))
    modules = {p[:-3].replace('/', '.') for p in paths}
    if not {'bot.test_bot_gate', 'proto.test_proto', 'conversions.54572-fuzzy-guard.test_hermes_host'} <= modules:
        raise ValueError('incomplete checkout')
    expectations = json.loads(Path('checks/expected.json').read_bytes())
    expected = Counter(expectations['base'])
    for marker, delta in expectations['components'].items():
        if marker in tracked:
            expected.update(delta)
    if 'checks/cases.json' in tracked:
        # Each checked-in component contributes both a deny and allow probe.
        expected['bot.test_kernel_probes'] += 2 * sum(p.startswith('checks/cases/') and p.endswith('.json') for p in tracked)
    # A feature owns its extra tests. Never edit a sibling's inventory or
    # replace the expected count for an existing module.
    additions = set()
    for name in sorted(p for p in tracked if Path(p).match('checks/suites/*.json')):
        block = json.loads(Path(name).read_bytes())
        for module, names in block['tests'].items():
            if module in expected or not names or len(set(names)) != len(names):
                raise ValueError(f'invalid test module in {name}: {module}')
            expected[module] = len(names)
            additions.update((module, test) for test in names)
        for case in block['probes']:
            if f'checks/cases/{case}.json' not in tracked:
                raise ValueError(f'missing probe in {name}: {case}')
            for mode in ('allow', 'deny'):
                additions.add(('bot.test_kernel_probes', f'test_probe_{mode}_mode[{case}]'))
    if set(expected) != modules:
        raise ValueError(f'undeclared or missing module: {set(expected) ^ modules}')
    with tempfile.TemporaryDirectory() as td:
        home = Path(td)
        env = suite_environment(home)
        report = (args.out or home/'report.xml').resolve()
        report.parent.mkdir(parents=True, exist_ok=True)
        pins = [sys.executable, '-I', 'checks/pins.py']
        subprocess.run(pins, env=env, check=True)
        subprocess.run([sys.executable,'-m','pytest','--strict-markers','--strict-config','-p','no:cacheprovider',
                        '-q','--tb=short','--junitxml='+str(report),*paths], env=env, check=True)
        ids = check(ET.parse(report).findall('.//testcase'),dict(expected))
        if not additions.issubset(ids):
            raise ValueError('missing component test identities')
        if args.expected is not None and len(ids) != args.expected:
            raise ValueError(f'unexpected number of tests: {len(ids)} != {args.expected}')
        subprocess.run(pins, env=env, check=True)
        if git('diff','--name-only','HEAD'):
            raise ValueError('tests modified tracked files')
        print('FULL_SUITE',json.dumps(dict(count=len(ids),modules=len(modules),head=git('rev-parse','HEAD'),
              tree=git('rev-parse','HEAD^{tree}'),cases=hashlib.sha256(json.dumps(ids).encode()).hexdigest())),flush=True)


if __name__ == '__main__':
    main()
