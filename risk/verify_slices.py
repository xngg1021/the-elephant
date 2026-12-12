"""Exercise the candidate trees, reusing the pinned host and test seat."""
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import xml.etree.ElementTree as ET

import yaml

from contract import git, require
from siblings import EXTRA


def tests(root, targets, count):
    report = Path(root + '.xml').resolve()
    home = Path('home-' + root).resolve()
    home.mkdir()
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home), HERMES_HOME=str(home / 'hermes'),
               KVNLOO_PLUGIN_CORE=str(Path('chain/memory-chain').resolve()), HERMES_AGENT_ROOT=str(Path('host').resolve()))
    sp.run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', '--tb=short',
            '--junitxml=' + str(report), *targets], cwd=root, env=env, check=True)
    cases = ET.parse(report).findall('.//testcase')
    require(len(cases) == count and not any(len(row) for row in cases), 'missing or skipped tests')
    require(not git('-C', root, 'diff', '--name-only', 'HEAD'), 'tracked changes')
    print('SLICE', root, git('-C', root, 'rev-parse', 'HEAD'), git('-C', root, 'rev-parse', 'HEAD^{tree}'), count)


def workflow(name):
    doc = yaml.load((Path('check-' + name) / EXTRA[name]).read_bytes(), Loader=yaml.BaseLoader)
    require(doc['permissions'] == {'contents': 'read'} and set(doc['on']) == {'pull_request'}, name)
    job, = doc['jobs'].values()
    require('continue-on-error' not in job, name)
    for step in job['steps']:
        require('continue-on-error' not in step, name)
        if 'checkout@' in step.get('uses', ''):
            require(step['with']['persist-credentials'] == 'false', name)
    return doc['on']['pull_request']['paths'], job


def check_workflows():
    paths, job = workflow('native')
    want = yaml.load(Path('.github/workflows/elephant-risk.yml').read_bytes(), Loader=yaml.BaseLoader)
    rows = want['jobs']['risks']['strategy']['matrix']['include']
    require([(r['os'], r['arch'], r['py']) for r in rows[1:]] ==
            [(r['os'], r['arch'], r['python']) for r in job['strategy']['matrix']['include']], 'platforms')
    require(job['steps'][1]['with']['ref'] == os.environ['CHAIN'] and EXTRA['native'] in paths, 'native inputs')
    paths, job = workflow('replay')
    require(paths == ['kernel/cases.json'] and job['steps'][0]['with']['fetch-depth'] == '0', 'case trigger')
    require(job['steps'][-1]['with']['if-no-files-found'] == 'error', 'receipt missing')
    steps = job['steps']
    require(steps[2]['if'] == steps[3]['if'] == "steps.inputs.outputs.ready == 'true'", 'upload gate')
    return steps[1]['run'], steps[2]['run']


def main():
    full = os.environ['LABEL'] == 'ubuntu-24.04'
    core = ['proto', 'conversions/54572-fuzzy-guard']
    for name in EXTRA:
        root = 'check-' + name
        require(git('-C', root, 'rev-parse', 'HEAD') == os.environ[name.upper()], 'wrong candidate')
        sp.run([sys.executable, '-I', '../check_pins.py'], cwd=root, check=True)
        if full:
            tests(root, core + ['bot'], 295 if name == 'pins' else 292)
        elif name == 'pins':
            tests(root, [EXTRA['pins']], 3)
        elif name == 'native':
            tests(root, ['proto', core[1] + '/test_fuzzy_guard.py'], 90)
    root = 'combined'
    require(git('-C', root, 'rev-parse', 'HEAD^{tree}') == os.environ['EXPECTED_TREE'], 'integration')
    sp.run([sys.executable, '-I', '../check_pins.py'], cwd=root, check=True)
    tests(root, core + (['bot', 'kernel/test_exports.py'] if full else [EXTRA['pins']]), 339 if full else 124)
    if full:
        gate, script = check_workflows()
        for n, key, cases in [(19, 'ENGINE', {'card-measurement'}), (20, 'JOINT', {'card-measurement', 'fuzzy-overlap'})]:
            merge = os.environ['PREVIEW' + str(n)]
            folder = Path('preview-' + str(n)).resolve()
            tmp = Path('proof-' + str(n)).resolve()
            tmp.mkdir()
            git('clone', '-q', '--no-hardlinks', '--no-checkout', '.', str(folder))
            git('-C', str(folder), 'checkout', '-q', '--detach', merge)
            env = dict(os.environ, RUNNER_TEMP=str(tmp), GITHUB_WORKSPACE=str(folder),
                       GITHUB_SHA=merge, CANDIDATE=os.environ[key])
            output = tmp / 'output'
            env['GITHUB_OUTPUT'] = str(output)
            sp.run(['bash', '-e', '-c', gate], cwd=folder, env=env, check=True)
            require(output.read_bytes() == b'ready=true\n', 'unexpected input drift')
            sp.run(['bash', '-e', '-c', script], cwd=folder, env=env, check=True)
            doc = json.loads((tmp / 'receipt/receipt.json').read_bytes())
            require(doc['merge'] == merge and set(doc['cases']) == cases, 'preview replay')
            print('PREVIEW', n, merge, sorted(cases))


if __name__ == '__main__':
    main()
