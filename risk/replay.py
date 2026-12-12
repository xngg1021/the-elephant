"""Exercise the real merger against synthetic parents with networking disabled."""
import json
import os
from pathlib import Path
import subprocess as sp
import sys
from contract import git, rehearsal, require

base, engine, joint = (os.environ[k] for k in ('BASE', 'ENGINE', 'JOINT'))
first = rehearsal()
for name, left, right, expected in [('engine', base, engine, {'card-measurement'}),
                                    ('guard', first, joint, {'fuzzy-overlap'})]:
    tree = git('merge-tree', '--write-tree', left, right)
    merged = git('-c', 'user.name=CI', '-c', 'user.email=ci@example.invalid', 'commit-tree', tree,
                 '-p', left, '-p', right, '-m', 'Synthetic merge only')
    folder = Path('proof') / name
    cmd = [sys.executable, 'joint/kernel/merge_receipt.py', '--repo', '.', '--out', str(folder)]
    sp.run(cmd + ['--base', left, '--candidate', right, '--merge', merged], check=True)
    sp.run(cmd + ['--verify'], check=True)
    doc = json.loads((folder / 'receipt.json').read_bytes())
    require(set(doc['cases']) == expected and doc['merge_tree'] == tree, 'replay scope')
    for case, row in doc['cases'].items():
        codes = {k: v['exit'] for k, v in row['stages'].items()}
        require(codes == dict(base=1, merged=0, allowed=0, withdrawn=1), 'wrong regression behavior')
        print('REPLAY_OK', case, tree, codes)
