from pathlib import Path
import yaml


def test_every_runner_is_complete():
    root=Path(__file__).resolve().parents[1]
    wf=yaml.safe_load((root/'.github/workflows/recut.yml').read_bytes())
    jobs=wf['jobs']['risks'];steps=jobs['steps']
    for step in steps:
        assert ('uses' in step) != ('run' in step), step.get('name')
    assert any('upload-artifact@' in s.get('uses','') for s in steps)
    targets=jobs['strategy']['matrix']['include']
    assert len(targets)>=6 and '3.13' in [s['py'] for s in targets]
    for task in ['recut/suite.py','native/suite.py ledger','recut/ledger.py','dispatch.py']:
        assert any(task in st.get('run','') and 'if' not in st for st in steps)
    code=(root/'recut/suite.py').read_text()
    assert 'checks/full_suite.py' in code and 'ubuntu-24.04' not in code and '128)' not in code
    assemble = (root/'recut/assemble.py').read_text()
    assert 'ubuntu-24.04' not in assemble and 'case-' in assemble and 'transplant(' in assemble
    assert 'if' not in next(x for x in steps if 'recut/suite.py' in x.get('run',''))


def test_audit_separates_runtime_tests_and_legacy(tmp_path):
    import runpy, subprocess
    layers = runpy.run_path(str(Path(__file__).with_name('layers.py')))
    files = {'proto/engine.py': 'import backlog_watch', 'proto/test_proto.py': 'import chain_core',
             'bot/backlog_watch.py': 'import os', 'kernel/historical.sh': 'echo bot/state.json',
             'kernel/merge_receipt.py': 'import subprocess; subprocess.run(["python", probe])',
             'checks/probes.py': 'import backlog_watch', '.github/workflows/tests.yml': 'name: tests'}
    subprocess.run(['git','init','-q'],cwd=tmp_path,check=True)
    for name, text in files.items():
        file=tmp_path/name
        file.parent.mkdir(parents=True,exist_ok=True)
        file.write_text(text)
    subprocess.run(['git','add','.'],cwd=tmp_path,check=True)
    info = layers['audit'](tmp_path)
    assert info['reverse'] == [(1,4,'proto/engine.py','bot/backlog_watch.py')]
    assert set(info['test_files']) == {'proto/test_proto.py','checks/probes.py'}
    assert 'kernel/historical.sh' in info['scripts']
    assert 'kernel/merge_receipt.py' in info['probe_launchers']
    assert '.github/workflows/tests.yml' in info['workflows']
    assert layers['tier']('conversions/guard/guard_matching.py') == 1
    assert layers['tier']('conversions/guard/fuzzy_guard_core.py') == 3