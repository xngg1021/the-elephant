"""Verify native JUnit identities and the exact set of CI reports."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
# The identities of the original reviewed tests, independent of optional features.
BASE_DIGEST = '05a0dec9c769a724ee6336fa17e87c0cfb1f1b345a90f4f97badae482038b3d0'

BASE_COUNTS = (410, 13)
TARGETS = (
    'ubuntu-24.04-x64-3.11',
    'ubuntu-24.04-x64-3.12',
    'ubuntu-24.04-x64-3.13',
    'ubuntu-24.04-x64-3.14',
    'ubuntu-24.04-arm-arm64-3.11',
    'ubuntu-24.04-arm-arm64-3.12',
    'ubuntu-24.04-arm-arm64-3.13',
    'ubuntu-24.04-arm-arm64-3.14',
    'windows-2025-x64-3.12',
    'windows-2025-x64-3.13',
    'windows-2025-x64-3.14',
    'macos-15-arm64-3.12',
    'macos-15-arm64-3.13',
    'macos-15-arm64-3.14',
    'windows-11-arm-arm64-3.13',
    'windows-11-arm-arm64-3.14',
)


def changes():
    additions = set()
    modules = set()
    for path in sorted((ROOT/'checks/suites').glob('*.json')):
        block = json.loads(path.read_bytes())
        for module, names in block['tests'].items():
            if module in modules or not names or len(set(names)) != len(names):
                raise ValueError(f'invalid test module: {module}')
            modules.add(module)
            additions.update((module, name) for name in names)
        for case in block['probes']:
            for mode in ('allow', 'deny'):
                item = ('bot.test_kernel_probes', f'test_probe_{mode}_mode[{case}]')
                if item in additions:
                    raise ValueError(f'duplicate case: {case}')
                additions.add(item)
    return additions, modules


def reviewed_counts():
    extra, modules = changes()
    return BASE_COUNTS[0] + len(extra), BASE_COUNTS[1] + len(modules)


def fingerprint(ids):
    return hashlib.sha256(json.dumps(sorted(ids)).encode()).hexdigest()


def reviewed_digest(ids, expected):
    if fingerprint(ids) != expected:
        raise ValueError('unreviewed test identities')
    return expected


def validate(ids):
    entries = set(ids)
    extra, _ = changes()
    if len(entries) != len(ids) or not extra <= entries:
        raise ValueError('missing or duplicate tests')
    reviewed_digest(entries - extra, BASE_DIGEST)
    if (len(ids), len({k for k, _ in ids})) != reviewed_counts():
        raise ValueError('unexpected suite counts')
    return fingerprint(entries)


def verify_matrix(folder, head, tree, cases=None):
    files = {'suite-' + name + '/suite.json' for name in TARGETS}
    if {p.relative_to(folder).as_posix() for p in folder.rglob('*') if p.is_file()} != files:
        raise ValueError('missing or unexpected reports')
    counts = reviewed_counts()
    for name in TARGETS:
        item = json.loads((folder/('suite-' + name)/'suite.json').read_bytes())
        if (type(item.get('count')) is not int or type(item.get('modules')) is not int or
                (item['count'], item['modules']) != counts):
            raise ValueError('incorrect test counts')
        if (item.get('head'), item.get('tree'), item.get('target')) != (head, tree, name):
            raise ValueError('wrong checkout or target')
        if cases is None:
            cases = item.get('cases')
        if not cases or item.get('cases') != cases:
            raise ValueError('different test identities')
        if set(item) != {'count', 'modules', 'head', 'tree', 'cases', 'target', 'ids'}:
            raise ValueError('invalid report fields')
        if validate([tuple(pair) for pair in item['ids']]) != cases:
            raise ValueError('incorrect test digest')
    print('Verified', len(TARGETS), 'reports for', head, tree, cases)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument('--record', type=Path)
    modes.add_argument('--verify-matrix', type=Path)
    args = parser.parse_args()
    head, tree = subprocess.check_output(['git', 'rev-parse', 'HEAD', 'HEAD^{tree}'], text=True).splitlines()
    if args.verify_matrix:
        return verify_matrix(args.verify_matrix, head, tree)
    target = os.environ['ELEPHANT_SUITE_TARGET']
    machine = platform.machine().lower()
    arch = {'x86_64': 'x64', 'amd64': 'x64', 'aarch64': 'arm64'}.get(machine, machine)
    system = {'linux': 'ubuntu', 'darwin': 'macos', 'win32': 'windows'}[sys.platform]
    if (target not in TARGETS or not target.startswith(system + '-') or
            not target.endswith('-%s-%d.%d' % (arch, *sys.version_info[:2]))):
        raise ValueError('incorrect target, architecture or interpreter')
    rows = ET.parse(args.record).findall('.//testcase')
    if any(len(row) for row in rows):
        raise ValueError('skipped or failed tests')
    ids = sorted((row.attrib['classname'], row.attrib['name']) for row in rows)
    data = dict(count=len(ids), modules=len({k for k, _ in ids}), head=head, tree=tree,
                target=target, cases=validate(ids), ids=ids)
    Path('suite.json').write_bytes(json.dumps(data).encode())


if __name__ == '__main__':
    main()
