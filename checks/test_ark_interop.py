"""Offline 3.1 <-> 3.2 exchange, with each interpreter pinned by the caller."""
from importlib.metadata import version
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


def packet(value):
    return json.dumps(value, sort_keys=True, allow_nan=False).encode()


def produce():
    from academic_research_kernel.state_db import ResearchStateDB
    db = ResearchStateDB()
    try:
        db.register_artifact('sample', 'computation_artifact', {
            'expression': '1 + 1', 'result': 2, 'verified': True, 'backend': 'manual', 'inputs': {}})
        db.add_claim('check', 'Part inspected', evidence=[('sample', 'supports', 'part.txt')],
                     metadata={'revision': 2, 'active': True})
        db.record_decision('accept', 'Inspection reviewed')
        return db.export_ceg_dict(), db.export_decision_ledger_dict()
    finally:
        db.close()


def consume(graph, ledger):
    from kernel.ark import validate_bytes
    output = validate_bytes(packet(graph), packet(ledger))
    assert output['decision_count'] == 1 and graph['claims'][0]['id'] == 'check'
    assert [a['locator'] for a in graph['evidence_anchors']] == ['part.txt']
    assert len(graph['support_edges']) == 1
    for g, d in [(dict(graph, graph_digest='0'*64), ledger),
                 (graph, dict(ledger, ledger_digest='0'*64))]:
        try:
            validate_bytes(packet(g), packet(d))
        except ValueError as exc:
            assert 'digest' in str(exc)
        else:
            raise AssertionError('accepted altered digest')


def restore(graph, ledger):
    from academic_research_kernel.state_db import ResearchStateDB
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'copy.sqlite3'
        original = packet([graph, ledger])
        for _ in range(2):
            db = ResearchStateDB(path)
            try:
                db.import_ceg_dict(graph)
                db.import_decision_ledger_dict(ledger)
            finally:
                db.close()
            reader = ResearchStateDB(path, readonly=True)
            try:
                assert packet([reader.export_ceg_dict(), reader.export_decision_ledger_dict()]) == original
            finally:
                reader.close()


def test_local_exchange():
    graph, ledger = produce()
    consume(graph, ledger)
    if version('academic-research-kernel') == '3.2.0':
        restore(graph, ledger)


def test_version_boundaries(monkeypatch):
    import pytest
    from bot import bundles
    from kernel import ark, exports
    for release, other in [('3.1.0', '3.2.0'), ('3.2.0', '3.1.0')]:
        monkeypatch.setattr(ark, 'version', lambda _: release)
        monkeypatch.setattr(bundles.subprocess, 'check_output', lambda *a, **kw: other)
        with pytest.raises(ValueError, match='does not match'):
            bundles.decision_claim_type('ark')
    with pytest.raises(ValueError, match='historical'):
        exports.corrected(b'{}')
    for unsupported in ('3.1.1', '3.2.0rc1', '3.2.1', '3.2.0+local'):
        monkeypatch.setattr(ark, 'version', lambda _: unsupported)
        with pytest.raises(ValueError, match='unsupported'):
            ark.ark_api()


def test_interop_job():
    import yaml
    steps = yaml.safe_load((ROOT/'.github/workflows/ark-exchange.yml').read_bytes())['jobs']['exchange']['steps']
    step, = [s for s in steps if s.get('name') == 'ARK cross-version exchange']
    assert not step.get('continue-on-error') and step['shell'] == 'bash'
    assert 'if' not in step
    for line in ('set -euo pipefail', 'academic-research-kernel==3.2.0',
                 'write 3.1.0', 'write 3.2.0', 'read 3.1.0', 'read 3.2.0', 'bot/test_exports.py'):
        assert line in step['run']


if __name__ == '__main__':
    sys.path.insert(0, str(ROOT))
    mode, expected, filename = sys.argv[1:]
    if not __debug__ or version('academic-research-kernel') != expected:
        raise RuntimeError('wrong interpreter or ARK version')
    path = Path(filename)
    if mode == 'write':
        path.write_bytes(packet(produce()))
    elif mode == 'read':
        payload = json.loads(path.read_bytes())
        consume(*payload)
        if expected == '3.2.0':
            restore(*payload)
    else:
        raise ValueError(mode)
    print('ARK exchange', expected, mode, path.name)
