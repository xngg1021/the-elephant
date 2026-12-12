"""Check all tracked bytes against component-owned SHA-256 inventories."""
import argparse
from hashlib import sha256
from pathlib import Path
import subprocess
import unicodedata


def git(*args):
    return subprocess.check_output(['git', *args])


def read_sheets(root=Path(".")):
    sheets = {}
    seen = set()

    def register(name):
        key = unicodedata.normalize('NFC', name.casefold())
        if key in seen:
            raise ValueError(f'duplicate or ambiguous path: {name}')
        seen.add(key)

    for path in sorted((root / 'checks/pins').glob('*.sha256')):
        register(path.relative_to(root).as_posix())
        if path.is_symlink() or not path.is_file():
            raise ValueError(f'invalid sheet: {path}')
        rows = {}
        for line in path.read_text(encoding='utf-8').splitlines():
            digest, name = line.split('  ', 1)
            if (not name or Path(name).as_posix() != name or '..' in Path(name).parts
                    or Path(name).is_absolute() or '\\' in name or ':' in name):
                raise ValueError(f'invalid pin path: {name}')
            register(name)
            rows[name] = digest
        if not rows:
            raise ValueError(f'empty sheet: {path}')
        sheets[path.relative_to(root).as_posix()] = rows
    if not sheets:
        raise ValueError('missing checksum sheets')
    return sheets


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--refresh', action='store_true', help='refresh listed paths only')
    refresh = parser.parse_args().refresh
    sheets = read_sheets()
    files = {name for sheet in sheets.values() for name in sheet}
    if not refresh:
        tree = set(git('ls-tree', '-rz', '--name-only', 'HEAD').decode().split('\0')[:-1])
        if tree != files | sheets.keys():
            raise ValueError(f'inventory mismatch: {sorted(tree ^ (files | sheets.keys()))}')
        for name in tree:
            if Path(name).is_symlink() or Path(name).read_bytes() != git('cat-file', 'blob', 'HEAD:' + name):
                raise ValueError(f'checkout differs from HEAD: {name}')
    updates = {}
    for file, sheet in sheets.items():
        rows = []
        for name, expected in sorted(sheet.items()):
            digest = sha256(Path(name).read_bytes()).hexdigest()
            if not refresh and digest != expected:
                raise ValueError(f'pin drift: {name}')
            rows.append(f'{digest}  {name}\n')
        updates[Path(file)] = ''.join(rows).encode()
    if refresh:
        for path, data in updates.items():
            if path.read_bytes() != data:
                path.write_bytes(data)
    print(f'{len(files)} pins in {len(sheets)} sheets')


if __name__ == '__main__':
    main()
