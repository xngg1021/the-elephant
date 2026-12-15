"""Executable edges use consumer rows and provider columns. CI fixtures are clients."""
import ast
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
GUARD = 'conversions/54572-fuzzy-guard/'
LEVELS = {
    1: ['proto/fams/*.py', GUARD + 'guard_matching.py'],
    2: ['kernel/ark.py', 'kernel/exports.py', 'kernel/merge_receipt.py', 'kernel/transition.py',
        'kernel/run.sh', 'checks/pins.py', 'checks/main_rules.py'],
    3: [GUARD + p + '.py' for p in ('__init__', 'hermes_adapter', 'fuzzy_guard_core')]
       + [GUARD + 'plugin.yaml', 'bot/bundles.py'],
    4: ['bot/' + p + '.py' for p in ('backlog_watch', 'batch_prep', 'decisions', 'operations',
                                     'publication_state', 'gate_post', 'record_digest', 'watch_reconciliation', 'watch_poll', 'watch_timing')]
       + ['checks/delivery.py', '.github/workflows/backlog-watch.yml'],
    5: ['render_site.py', '.github/workflows/site.yml', 'kernel/historical.sh'],
}
TOOLS = {'bot/conftest.py', 'checks/probes.py', 'checks/full_suite.py', 'checks/ark_light.py',
         'proto/bench_index.py', '.github/workflows/tests.yml', '.github/workflows/pin-check.yml',
         '.github/workflows/edition.yml', '.github/workflows/replay.yml'}


def layers():
    files = subprocess.check_output(['git', 'ls-files', '-z'], cwd=ROOT).decode().split('\0')[:-1]
    result = {}
    for path in map(Path, files):
        name = path.as_posix()
        if path.suffix not in ('.py', '.sh', '.yml', '.yaml'):
            continue
        if name in TOOLS or name.startswith('checks/cases/') or path.match('test_*.py'):
            continue
        matches = [n for n, patterns in LEVELS.items() if any(path.match(p) for p in patterns)]
        assert len(matches) == 1, (name, matches)
        result[name] = matches[0]
    return result


def targets(name, source, levels):
    modules = {Path(p).stem: p for p in levels if p.endswith('.py') and not p.endswith('/__init__.py')}
    if name == GUARD + 'plugin.yaml':
        yield GUARD + '__init__.py'
    if not name.endswith('.py'):
        for module, path in modules.items():
            if path in source or path[:-3].replace('/', '.') in source.split():
                yield path
        if 'from pins import' in source:
            yield 'checks/pins.py'
        return
    for node in ast.walk(ast.parse(source)):
        names = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ''] + [a.name for a in node.names]
        elif isinstance(node, ast.Call):
            fn = ast.unparse(node.func).split('.')[-1]
            if fn in ('__import__', 'import_module', 'spec_from_file_location'):
                assert isinstance(node.args[0], ast.Constant), (name, 'unresolved import')
                names = [node.args[0].value]
            if fn == 'run_path':
                paths = [a.value for a in ast.walk(node.args[0]) if isinstance(a, ast.Constant)
                         and isinstance(a.value, str) and a.value.endswith('.py')]
                assert len(paths) == 1 and Path(paths[0]).stem in modules, (name, 'unresolved script')
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            value = node.value
            if value.rsplit('/', 1)[-1] in {'run-record.md', 'STRATEGY.md', 'index.html'}:
                yield 'render_site.py'
            if value.endswith('.py') or value == 'bot.bundles':
                names = [value.rsplit('/', 1)[-1].removesuffix('.py')]
        for dep in filter(None, names):
            short = dep.split('.')[-1]
            if short in modules:
                yield modules[short]
            elif levels[name] == 1 and isinstance(node, (ast.Import, ast.ImportFrom, ast.Call)):
                # Imported attributes of a reviewed module are not separate imports.
                if not isinstance(node, ast.ImportFrom) or not node.module or dep == node.module:
                    assert dep.split('.')[0] in sys.stdlib_module_names, (name, dep)


def dependencies(levels, read):
    graph = {p: set(targets(p, read(p), levels)) - {p} for p in levels}
    reverse = sorted((a, b) for a, deps in graph.items() for b in deps if levels[a] < levels[b])
    assert not reverse, reverse
    tuple(TopologicalSorter(graph).static_order())
    return graph


def test_runtime_layers():
    dependencies(layers(), lambda p: (ROOT / p).read_text(encoding='utf-8'))


@pytest.mark.parametrize('snippet', ['from bot import operations', 'import hermes_adapter',
                                     'importlib.import_module("render_site")', 'open("run-record.md")',
                                     'import tools.fuzzy_match', '__import__(variable)'])
def test_reject_reverse_edges(snippet):
    levels = layers()
    with pytest.raises(AssertionError):
        dependencies(levels, lambda p: snippet if p == GUARD + 'guard_matching.py' else '')


@pytest.mark.parametrize('client,snippet', [
    ('kernel/ark.py', 'subprocess.run(["python", "bot/gate_post.py"])'),
    ('kernel/exports.py', 'from conversions import hermes_adapter'),
    ('bot/operations.py', 'runpy.run_path(script)'),
    ('bot/record_digest.py', 'open("archive/run-record.md")'),
    ('bot/backlog_watch.py', 'import render_site'),
])
def test_reject_upper_layer_calls(client, snippet):
    with pytest.raises(AssertionError):
        dependencies(layers(), lambda p: snippet if p == client else '')


def test_reject_same_layer_cycle():
    code = {'bot/a.py': 'import b', 'bot/b.py': 'import a'}
    with pytest.raises(CycleError):
        dependencies(dict.fromkeys(code, 4), code.get)


def test_watch_and_projection_stay_separate():
    watch, pages = [(ROOT / '.github/workflows' / p).read_text(encoding='utf-8')
                    for p in ('backlog-watch.yml', 'site.yml')]
    assert 'render_site' not in watch and 'gh-pages' not in watch
    assert 'contents: read' in pages and 'contents: write' not in pages and 'git push' not in pages
    assert 'ops-state' in watch and 'ops-state' in pages and 'render_site.py' in pages
