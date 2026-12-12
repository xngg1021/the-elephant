from pathlib import Path
import json
import os
import subprocess as sp
import sys
from campaign import checkout, digest, git, require, identity


def verify():
    meta = identity()
    edition = 'archive/ark-3.1.0-edition-1'
    original = '776805fe6b9ae2c5748b18d5afa9ad7c814ef38d'
    require(git('ledger', 'rev-parse', 'HEAD^^') == original, 'edition lineage')
    require(not git('ledger', 'diff', '--name-only', os.environ['OPS'], 'HEAD', '--', 'bot', '.github'), 'ledger scope')
    require(checkout(Path('ledger')) == checkout(Path('converted')), 'autocrlf drift')
    for label, ref, base in [('ledger', 'LEDGER', 'OPS'), ('engine', 'ENGINE', 'BASE'), ('joint', 'JOINT', 'ENGINE')]:
        require(git(label, 'rev-parse', 'HEAD') == os.environ[ref], label)
        require(git(label, 'merge-tree', '--write-tree', os.environ[base], 'HEAD') == git(label, 'rev-parse', 'HEAD^{tree}'), 'merge tree')
    require(git('joint', 'rev-parse', 'HEAD^') == os.environ['ENGINE'], 'stacked parent')
    require(not git('joint', 'diff', '--name-only', os.environ['ENGINE'], 'HEAD', '--', 'bot', 'proto', '.github', 'kernel/exports.py', 'kernel/ledger-ref.txt'), 'joint scope')
    paths = git('ledger', 'ls-tree', '-r', '--name-only', original, '--', edition).splitlines()
    require(len(paths) == 47, 'edition input count')
    for engine, label in [('engine', 'converted'), ('joint', 'ledger')]:
        root = Path(label)
        folder = root / edition
        require(not folder.exists(), 'existing edition')
        cmd = [sys.executable, engine + '/kernel/exports.py', label]
        sp.run(cmd, check=True)
        site = Path('site-' + engine)
        sp.run([sys.executable, engine + '/render_site.py', '--ledger', label, '--out', site], check=True)
        for page in ['index.html', edition + '.sha256.txt.html']:
            require((site / page).stat().st_size > 0, 'missing site output')
        sp.run([*cmd, '--build-edition'], check=True)
        require(set(paths) == {p.relative_to(root).as_posix() for p in folder.rglob('*') if p.is_file()}, 'edition output set')
        for n in paths:
            require((root / n).read_bytes() == sp.check_output(['git', '-C', root, 'show', original + ':' + n]), n)
        raw = (folder / 'supersessions.json').read_bytes()
        require(len(json.loads(raw)['pairs']) == 23, 'historical pairs')
        require((root / (edition + '.sha256.txt')).read_bytes() == (digest(raw) + '  ark-3.1.0-edition-1/supersessions.json\n').encode(), 'digest')
        duplicate = sp.run([*cmd, '--build-edition'], capture_output=True)
        require(duplicate.returncode != 0 and b'refusing to replace' in duplicate.stderr, 'duplicate accepted')
        print('EDITION', meta['cell'], engine, label, len(paths), digest(raw), 'duplicate rejected')


if __name__ == '__main__':
    verify()
