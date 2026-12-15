"""Optional offline ARK export and edition checks in a separate reduced environment."""
from importlib.metadata import version
from importlib.util import find_spec
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import sysconfig
import tempfile
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from checks.full_suite import check

OMITTED = ('numpy', 'scipy', 'statsmodels')
MODULES = {'bot.test_ark': 5, 'bot.test_exports': 6, 'checks.test_edition': 7}


def validate_report(report):
    return check(report.findall('.//testcase'), MODULES)


def validate_dependencies(code, output):
    expected = sorted(f'academic-research-kernel 3.1.0 requires {name}, which is not installed.'
                      for name in OMITTED)
    if code != 1 or sorted(output.splitlines()) != expected:
        raise ValueError(f'unexpected pip check result ({code}): {output!r}')


def verify_environment():
    if version('academic-research-kernel') != '3.1.0':
        raise RuntimeError('expected academic-research-kernel==3.1.0')
    present = [name for name in OMITTED if find_spec(name) is not None]
    if present:
        raise RuntimeError(f'use a separate light environment, found {present}')
    # Check the complete diagnostic set, including unrelated dependency problems.
    result = subprocess.run([sys.executable, '-IB', '-m', 'pip', '--no-cache-dir', 'check'],
                            text=True, stdout=subprocess.PIPE)
    validate_dependencies(result.returncode, result.stdout)
    print(result.stdout, end='', flush=True)


def main():
    verify_environment()
    executable = 'academic-research-kernel' + ('.exe' if os.name == 'nt' else '')
    ark = Path(sysconfig.get_path('scripts')) / executable
    with tempfile.TemporaryDirectory() as folder:
        report = Path(folder) / 'results.xml'
        env = dict(os.environ, ARK=str(ark.resolve(strict=True)), PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',
                   PYTHONDONTWRITEBYTECODE='1', PYTHONNOUSERSITE='1', GIT_ALLOW_PROTOCOL='file',
                   GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')
        for name in ('PYTHONPATH', 'PYTEST_ADDOPTS', 'PYTEST_PLUGINS'):
            env.pop(name, None)
        paths = [name.replace('.', '/') + '.py' for name in MODULES]
        subprocess.run([sys.executable, '-IB', '-m', 'pytest', '-q', '-p', 'no:cacheprovider',
                        '--strict-config', '--strict-markers', '--basetemp', str(Path(folder) / 'tests'),
                        '--junitxml', str(report), *paths], cwd=ROOT, env=env, check=True)
        cases = validate_report(ElementTree.parse(report))
    print('ARK_LIGHT', json.dumps(dict(count=len(cases), modules=MODULES, ark='3.1.0',
                                      jsonschema=version('jsonschema'), python=platform.python_version(),
                                      os=platform.system(), machine=platform.machine(),
                                      missing=OMITTED, pip_check=1), sort_keys=True))


if __name__ == '__main__':
    main()
