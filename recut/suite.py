"""Check pinned sources in clean worktrees and fail on missed cases or skips."""
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import xml.etree.ElementTree as ET
from replay import G as git


def test(root, paths, expected):
    home = Path('isolated-' + root).resolve()
    home.mkdir()
    report = home / 'junit.xml'
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home), HERMES_HOME=str(home/'hermes'),
               KVNLOO_PLUGIN_CORE=str(Path('chain/memory-chain').resolve()), HERMES_AGENT_ROOT=str(Path('host').resolve()))
    sp.run([sys.executable,'-I','checks/pins.py'], cwd=root, env=env, check=True)
    sp.run([sys.executable,'-m','pytest','-q','--strict-markers','-p','no:cacheprovider','--tb=short',
            '--junitxml='+str(report),*paths], cwd=root, env=env, check=True)
    rows = ET.parse(report).findall('.//testcase')
    assert len(rows)==expected and not any(len(t) for t in rows), (root, len(rows), expected)
    assert not git('-C',root,'diff','--name-only','HEAD')
    print('TESTED',root,git('-C',root,'rev-parse','HEAD'),git('-C',root,'rev-parse','HEAD^{tree}'),len(rows),flush=True)


if __name__=='__main__':
    heads = json.loads(Path('recut/heads.json').read_bytes())
    core = ['proto','conversions/54572-fuzzy-guard']
    full = os.environ['LABEL']=='ubuntu-24.04'
    assert git('-C','combined','rev-parse','HEAD^{tree}') == os.environ['EXPECTED_TREE']
    if full:
        counts = {'foundation':298,'ark':303,'watch':304,'publish':307,'edition':305,'guard':326,'replay':302,'native':298}
        assert counts.keys() == heads.keys()
        for key, count in counts.items():
            root = 'case-'+key
            assert git('-C',root,'rev-parse','HEAD') == heads[key]
            test(root, core+['bot']+(['checks/test_edition.py'] if key=='edition' else []), count)
    test('combined',core+(['bot','checks/test_edition.py'] if full else ['bot/test_chain.py','bot/test_pins.py']),351 if full else 128)
