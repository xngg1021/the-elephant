import hashlib
import json
import sys
from pathlib import Path

import pytest

from kernel.ark import GRAPH, validate_pair
from bot.bundles import publish_pair, verify_bundles


def test_second_export_failure_never_publishes_half_pair(tmp_path):
    def fail(*args):
        if 'export-decisions' in args:
            raise RuntimeError('second export failed')
        Path(args[-1]).write_text('{}')

    with pytest.raises(RuntimeError, match='second export failed'):
        publish_pair(fail, tmp_path, 'sample')
    assert list(tmp_path.iterdir()) == []


@pytest.fixture
def observed(tmp_path, monkeypatch):
    from bot import record_digest

    # Run real ARK in a clean checkout-shaped directory, not on a live ledger.
    root = tmp_path / 'repo with spaces'
    (root / "bot").mkdir(parents=True)
    source = root / 'digest.json'
    source.write_bytes(b'{"changes": [], "item_count": 0}\n')
    out = root / 'bot/receipts'
    monkeypatch.setattr(record_digest, 'ROOT', root)
    monkeypatch.setattr(sys, 'argv', ['record_digest.py', str(source), str(out)])
    assert record_digest.main() == 0
    first = (out / 'latest-card.json').read_bytes()
    assert record_digest.main() == 0
    assert (out / 'latest-card.json').read_bytes() == first
    card = json.loads(first)['kernel']
    bundle = out / card['directory']
    graph, = bundle.glob('*-ceg.json')
    ledger, = bundle.glob('*-decisions.json')
    assert hashlib.sha256(graph.read_bytes()).hexdigest() == card['graph_sha256']
    assert hashlib.sha256(ledger.read_bytes()).hexdigest() == card['decisions_sha256']
    assert {a['locator'] for a in json.loads(graph.read_bytes())['evidence_anchors']} == {'digest.json'}
    return graph, ledger


def test_real_exports_detect_post_digest_edits(observed):
    from bot import record_digest

    graph, ledger = observed
    latest = graph.parents[1] / 'latest-card.json'
    source = Path(sys.argv[1])
    old = source.read_bytes()
    source.write_bytes(old + b' ')
    assert record_digest.main() == 0
    newer = latest.read_bytes()
    assert json.loads(newer)['digest_sha256'] == hashlib.sha256(old + b' ').hexdigest()
    source.write_bytes(old)
    assert record_digest.main() == 0
    assert latest.read_bytes() == newer
    original = graph.read_bytes()
    graph.write_bytes(original.replace(b'digest.json', b'other.json'))
    with pytest.raises(ValueError, match='graph_digest mismatch'):
        validate_pair(graph, ledger)
    graph.write_bytes(original)
    data = json.loads(ledger.read_bytes())
    data['ledger_digest'] = '0' * 64
    ledger.write_text(json.dumps(data))
    with pytest.raises(ValueError, match='ledger_digest mismatch'):
        validate_pair(graph, ledger)


def test_active_bundle_verifies_delivered_bytes_and_cards(observed):
    graph, ledger = observed
    receipts = graph.parent.parent
    verify_bundles(receipts)

    original = ledger.read_bytes()
    ledger.write_bytes(original + b'\n')  # Still semantically valid, but not the published bytes.
    with pytest.raises(ValueError, match='bundle directory'):
        verify_bundles(receipts)
    ledger.write_bytes(original)

    card_path = receipts / 'latest-card.json'
    card = json.loads(card_path.read_bytes())
    card['kernel']['graph_sha256'] = '0' * 64
    card_path.write_text(json.dumps(card))
    with pytest.raises(ValueError, match='card binding'):
        verify_bundles(receipts)
    for key in ('directory', 'graph_sha256', 'decisions_sha256'):
        del card['kernel'][key]
    card_path.write_text(json.dumps(card))
    with pytest.raises(ValueError, match='card binding'):
        verify_bundles(receipts)


def test_retry_requires_both_original_validation_reports(observed):
    graph, ledger = observed
    bundle = graph.parent
    prefix = graph.name.removesuffix(GRAPH)
    reports = {action: bundle / (prefix + suffix) for action, suffix in (
        ('validate-ceg', '-validation.json'), ('validate-decisions', '-decisions-validation.json'))}
    originals = {action: path.read_bytes().decode('utf-8') for action, path in reports.items()}

    def replay(_, action, *args):
        if action in originals:
            return originals[action]
        source = {'export-ceg': graph, 'export-decisions': ledger}[action]
        Path(args[-1]).write_bytes(source.read_bytes())

    assert publish_pair(replay, bundle.parent, prefix)['directory'] == bundle.name
    for action, report in reports.items():
        report.unlink()
        with pytest.raises(ValueError, match='validation report'):
            verify_bundles(bundle.parent)
        with pytest.raises(ValueError, match='existing bundle'):
            publish_pair(replay, bundle.parent, prefix)
        assert not report.exists()
        report.write_text('{"valid": false}')
        with pytest.raises(ValueError, match='validation report'):
            verify_bundles(bundle.parent)
        with pytest.raises(ValueError, match='existing bundle'):
            publish_pair(replay, bundle.parent, prefix)
        assert report.read_text() == '{"valid": false}'
        report.write_bytes(originals[action].encode('utf-8'))


def test_validation_report_preserves_exact_utf8_and_refuses_invalid_delivery(tmp_path, monkeypatch):
    from bot import bundles
    prefix = 'sample'
    valid = '{"valid":true}\r\n'
    def generate(_, action, *args):
        if action.startswith('export-'):
            Path(args[-1]).write_bytes(b'{}')
            return ''
        return valid
    monkeypatch.setattr(bundles, 'validate_pair', lambda *_: {'graph_sha256':'a'*64,'decisions_sha256':'b'*64})
    target = tmp_path / publish_pair(generate, tmp_path, prefix)['directory']
    report = target / 'sample-validation.json'
    assert report.read_bytes() == valid.encode()
    verify_bundles(tmp_path)
    extra = target / 'stale-validation.json'
    extra.write_text('{}')
    with pytest.raises(ValueError, match='unexpected bundle'):
        verify_bundles(tmp_path)


def test_invalid_ark_verdict_cannot_publish_success(tmp_path):
    def invalid(_, action, *args):
        if action.startswith('export-'):
            Path(args[-1]).write_bytes(b'{}')
        return '{"valid":false}'
    with pytest.raises(ValueError, match='failed validation'):
        publish_pair(invalid,tmp_path,'sample')
    assert not list(tmp_path.iterdir())
