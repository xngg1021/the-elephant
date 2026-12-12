"""Fork-only transport of ledger snapshots. No third-party dependencies."""
from pathlib import Path
import hashlib
import json
import os
import platform
import runpy
import subprocess as sp
import sys
import sysconfig
import tempfile
import zipfile

PLATFORMS = {'ubuntu-24.04': ('Linux', 'x64'), 'ubuntu-24.04-arm': ('Linux', 'arm64'),
             'windows-2025': ('Windows', 'x64'), 'windows-11-arm': ('Windows', 'arm64'),
             'macos-15': ('Darwin', 'arm64')}
PYTHONS = ('3.11', '3.12', '3.14')
LICENSE = '5ad725ef75c1c555a9679e08054ead2162bcf94316a95792f9a06df8a89f1a23'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def cells():
    return {f'{label}-{py}' for label in PLATFORMS for py in PYTHONS}


def check_set(found, wanted):
    require(sorted(found) == sorted(wanted), 'missing, duplicate or unexpected entries')


def check_origin(row, expected):
    for key, value in expected.items():
        require(row[key] == value, 'wrong origin: ' + key)


def check_suite(rc, problems, names, count, required):
    require(rc == 0 and not problems, f'pytest failed or skipped: {problems}')
    require(len(names) == len(set(names)) == count, 'case count or duplicate test')
    require(required <= set(names), f'missing cases: {required - set(names)}')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def git(root, *args):
    return sp.check_output(['git', '-C', root, *args]).decode().strip()


def identity():
    label, py = os.environ['LABEL'], os.environ['PY_VERSION']
    system, arch = PLATFORMS[label]
    machine = platform.machine().lower()
    target = sysconfig.get_platform().lower()
    require(platform.system() == system and platform.python_version().startswith(py + '.'), 'wrong OS or Python')
    require(os.environ['RUNNER_ARCH'].lower() == arch and sys.maxsize > 2**32, 'runner mismatch')
    require(machine in ({'amd64', 'x86_64'} if arch == 'x64' else {'arm64', 'aarch64'}), 'CPU mismatch')
    if system == 'Windows':
        require(target == ('win-arm64' if arch == 'arm64' else 'win-amd64'), 'emulated Python')
    if system == 'Linux':
        require(target.endswith(machine), 'wrong ABI')
    return dict(cell=f'{label}-{py}', system=system, arch=arch, target=target,
                python=platform.python_version(), build=platform.python_build(), release=platform.release())


def campaign():
    return {k: os.environ[k] for k in ('GITHUB_RUN_ID', 'GITHUB_RUN_ATTEMPT', 'GITHUB_SHA', 'LEDGER', 'ENGINE')}


def checkout(root):
    require(git(root, 'rev-parse', 'HEAD') == os.environ['LEDGER'], 'ledger HEAD')
    listing = git(root, 'ls-tree', '-r', 'HEAD').splitlines()
    require(len(listing) == 363, 'ledger file count')
    content = {}
    for line in listing:
        spec, name = line.split('\t', 1)
        raw = (root / name).read_bytes()
        oid = hashlib.sha1(b'blob %d\0' % len(raw) + raw).hexdigest()
        require(oid == spec.split()[2], 'checkout byte mismatch: ' + name)
        content[name] = raw
    pins = json.loads(content['kernel/receipts.json'])['files']
    require(len(pins) == 74 and all(digest(content[n]) == d for n, d in pins.items()), 'ledger pins')
    require(digest(content['LICENSE']) == LICENSE, 'license drift')
    print('LEDGER_BYTES', root, len(content), len(pins), 'mismatches=0')
    return content


def inventory(folder, api):
    keys = api['pairs'](api['file_names'](folder))
    require(len(keys) == 24, 'pair count')
    state = []
    for key in keys:
        graph = json.loads((folder / (key + '-ceg.json')).read_bytes())
        decisions = json.loads((folder / (key + '-decisions.json')).read_bytes())
        state.append([key, graph['graph_digest'], decisions['ledger_digest'], len(decisions['decisions'])])
    return digest(json.dumps(state, sort_keys=True).encode())


def probe_fs():
    with tempfile.TemporaryDirectory(dir='.') as tmp:
        p = Path(tmp) / 'Evidence \u03a9'
        p.write_bytes(b'original')
        sensitive = not (p.parent / p.name.lower()).exists()
        try:
            p.with_suffix('.missing').replace(p)
        except FileNotFoundError:
            require(p.read_bytes() == b'original', 'failed replace changed target')
        else:
            raise ValueError('missing source accepted')
        new = p.with_suffix('.new')
        with new.open('wb') as f:
            f.write(b'new')
            f.flush()
            os.fsync(f.fileno())
        with p.open('rb') as reader:
            try:
                new.replace(p)
            except PermissionError:
                require(os.name == 'nt' and p.read_bytes() == b'original', 'failed replace lost target')
            require(reader.read() == b'original', 'changed open reader')
        if new.exists():
            new.replace(p)
        require(p.read_bytes() == b'new', 'replace after close')
        return sensitive


def main(mode):
    meta = identity()
    print('NATIVE', meta)
    require(git('repo', 'rev-parse', 'HEAD') == os.environ['ENGINE'], 'engine HEAD')
    require(Path('repo/kernel/ledger-ref.txt').read_text(encoding='utf-8').strip() == os.environ['LEDGER'], 'ledger ref')
    api = runpy.run_path('repo/kernel/exports.py')
    files = checkout(Path('ledger'))
    require(checkout(Path('converted')) == files, 'autocrlf changed bytes')
    expected = dict(campaign(), schema='ledger-raw-v1', dependencies='stdlib-only',
                    raw=digest(json.dumps({n: digest(b) for n, b in files.items()}, sort_keys=True).encode()),
                    logical=inventory(Path('ledger'), api))
    row = dict(expected, **meta, case_sensitive=probe_fs())
    if mode == 'produce':
        with zipfile.ZipFile('snapshot.zip', 'x', compression=zipfile.ZIP_DEFLATED) as archive:
            for name, raw in files.items():
                archive.writestr(name, raw)
            archive.writestr('receipt.json', json.dumps(row))
        print('ORIGIN', json.dumps(row))
        return
    require(mode == 'consume', 'unknown mode')
    names = {f"origin-{expected['GITHUB_RUN_ATTEMPT']}-{c}": c for c in cells()}
    check_set([p.name for p in Path('incoming').iterdir()], names)
    imported = []
    for name, cell in sorted(names.items()):
        label, version = cell.rsplit('-', 1)
        system, arch = PLATFORMS[label]
        with zipfile.ZipFile(Path('incoming') / name / 'snapshot.zip') as archive:
            check_set(archive.namelist(), [*files, 'receipt.json'])
            src = json.loads(archive.read('receipt.json'))
            check_origin(src, dict(expected, cell=cell, system=system, arch=arch))
            require(src['python'].startswith(version + '.'), 'producer interpreter')
            with tempfile.TemporaryDirectory(dir='.') as tmp:
                for path, raw in files.items():
                    require(archive.getinfo(path).file_size == len(raw), 'size mismatch')
                    data = archive.read(path)
                    require(data == raw, 'snapshot byte drift')
                    if path.endswith(('-ceg.json', '-decisions.json')):
                        dest = Path(tmp) / path
                        dest.parent.mkdir(exist_ok=True, parents=True)
                        dest.write_bytes(data)
                        require(dest.read_bytes() == raw, 'restore drift')
                require(inventory(Path(tmp), api) == expected['logical'], 'pair inventory mismatch')
            imported.append(src['cell'])
    check_set(imported, cells())
    print('CONSUMED', json.dumps(dict(row, sources=imported)))


if __name__ == '__main__':
    main(sys.argv[1])
