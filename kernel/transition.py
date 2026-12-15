"""One reviewed transition. An incremental diff always goes through the normal gate."""
import hashlib
import json
from pathlib import Path
import runpy
import tempfile

LEGACY = {'47ef83125ec50b28741b9af9e58d7708e1466e49',   # upstream main
          '9c7c1229e8de26056521b1c6f88808f5d8f924de'}   # fork main
DEVELOPMENT = '064eeac24dcba7f459275e283f2ecd54867afaa9'
# A frozen review inventory. No operational code or worktree is loaded.
POLICY = json.loads((Path(__file__).resolve().parents[1]/'checks/transition.json').read_bytes())
GROUPS = POLICY['groups']
RETIRED = {'kernel/receipts.json', 'kernel/engine-manifest.txt'}


def audit(git, repo, base, merged):
    def files(rev):
        return set(git(repo, 'ls-tree', '-rz', '--name-only', rev).decode().split('\0')[:-1])

    def verify(rev, entries, expected):
        if set(entries) != expected:
            raise ValueError(f'inventory mismatch: {sorted(set(entries) ^ expected)}')
        for name, digest in entries.items():
            if digest != hashlib.sha256(git(repo, 'show', f'{rev}:{name}')).hexdigest():
                raise ValueError(f'pin drift in {rev}: {name}')

    old, new = files(base), files(merged)
    manifest = git(repo, 'show', f'{base}:kernel/engine-manifest.txt').decode().splitlines()
    if sorted(old) != sorted(x.strip() for x in manifest if x.strip() and not x.startswith('#')):
        raise ValueError('legacy manifest mismatch')
    if old - new != RETIRED:
        raise ValueError('unexpected path retirement')
    receipt = json.loads(git(repo, 'show', f'{base}:kernel/receipts.json'))
    if receipt['algorithm'] != 'sha256':
        raise ValueError('legacy algorithm mismatch')
    verify(base, receipt['files'], old - RETIRED)
    # Use the production reader: dormant parent rows must not supersede a
    # component. Every active entry, including unchanged inputs, is checked.
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        (root/'checks/pins').mkdir(parents=True)
        for path in new:
            if Path(path).parent.as_posix() == 'checks/pins' and path.endswith('.sha256'):
                (root/path).write_bytes(git(repo, 'show', f'{merged}:{path}'))
        reader = runpy.run_path(str(Path(__file__).resolve().parents[1]/'checks/pins.py'))['read_sheets']
        sheets = reader(root)
    verify(merged, {k: v for sheet in sheets.values() for k,v in sheet.items()}, new - sheets.keys())
    return {'checkpoint': DEVELOPMENT, 'groups': GROUPS, 'added': sorted(new-old),
            'removed': sorted(old-new), 'legacy_pins': len(old-RETIRED), 'active_pins': len(new)-len(sheets),
            'sheets': sorted(sheets)}
