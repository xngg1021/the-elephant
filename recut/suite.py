"""Run every candidate and the joint tree on every native runner."""
from pathlib import Path
import hashlib
import json
import os
import platform
import subprocess as sp
import sys
import xml.etree.ElementTree as ET
from replay import G as git


def run_suite(key, root, count):
    out = Path('reports').resolve()
    out.mkdir(exist_ok=True)
    xml = out/(key+'.xml')
    env = dict(os.environ, KVNLOO_PLUGIN_CORE=str(Path('chain/memory-chain').resolve()),
               HERMES_AGENT_ROOT=str(Path('host').resolve()))
    sp.run([sys.executable, '-I', 'checks/full_suite.py', '--out', str(xml), '--expected', str(count)],
           cwd=root, env=env, check=True)
    rows = ET.parse(xml).findall('.//testcase')
    ids = sorted((t.attrib['classname'], t.attrib['name']) for t in rows)
    if len(ids) != count or len(set(ids)) != count or any(len(t) for t in rows):
        raise ValueError(f'incomplete native results for {key}')
    head = git('-C',root,'rev-parse','HEAD')
    tree = git('-C',root,'rev-parse','HEAD^{tree}')
    info = dict(name=key, head=head, tree=tree, count=len(ids), os=platform.system(), arch=platform.machine(),
                python=platform.python_version(), cases=hashlib.sha256(json.dumps(ids).encode()).hexdigest(),
                run=os.environ.get('GITHUB_RUN_ID'), attempt=os.environ.get('GITHUB_RUN_ATTEMPT'))
    expected_digest = json.loads(Path('recut/digests.json').read_bytes())[key]
    if info['cases'] != expected_digest:
        raise ValueError(f'test inventory drift: {key}')
    (out/(key+'.json')).write_text(json.dumps(info, sort_keys=True), encoding='utf-8')
    print('TESTED',root,head,tree,len(ids),flush=True)


def main():
    heads = json.loads(Path('recut/heads.json').read_bytes())
    counts = json.loads(Path('recut/counts.json').read_bytes())
    expected = {'foundation','ark','native','watch','publish','edition','guard','replay'}
    assert set(heads) == expected and set(counts) == expected | {'combined'}
    assert git('-C','combined','rev-parse','HEAD^{tree}') == os.environ['EXPECTED_TREE']
    failed = []
    for key in [*heads,'combined']:
        root = 'combined' if key=='combined' else 'case-'+key
        if key != 'combined' and git('-C',root,'rev-parse','HEAD') != heads[key]:
            raise ValueError('unexpected head: '+key)
        try:
            run_suite(key,root,counts[key])
        except (sp.CalledProcessError,ValueError) as exc:
            failed.append(key)
            print('FAILED',key,exc,flush=True)
    if failed:
        raise SystemExit('Failed suites: '+', '.join(failed))


if __name__ == '__main__':
    main()
