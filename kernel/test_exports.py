import hashlib
import json
import sys
from pathlib import Path

import pytest

from kernel import exports
from kernel.exports import GRAPH, main, pairs, publish_pair, validate_pair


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
    card = json.loads((out / 'latest-card.json').read_bytes())['kernel']
    bundle = out / card['directory']
    graph, = bundle.glob('*-ceg.json')
    ledger, = bundle.glob('*-decisions.json')
    assert hashlib.sha256(graph.read_bytes()).hexdigest() == card['graph_sha256']
    assert hashlib.sha256(ledger.read_bytes()).hexdigest() == card['decisions_sha256']
    assert {a['locator'] for a in json.loads(graph.read_bytes())['evidence_anchors']} == {'digest.json'}
    return graph, ledger


def test_real_exports_detect_post_digest_edits(observed):
    graph, ledger = observed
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


def test_active_bundle_verifies_delivered_bytes_and_cards(observed, monkeypatch):
    graph, ledger = observed
    receipts = graph.parent.parent
    monkeypatch.setattr(sys, 'argv', ['exports.py', str(receipts.parent.parent)])
    main()

    original = ledger.read_bytes()
    ledger.write_bytes(original + b'\n')  # Still semantically valid, but not the published bytes.
    with pytest.raises(ValueError, match='bundle directory'):
        main()
    ledger.write_bytes(original)

    card_path = receipts / 'latest-card.json'
    card = json.loads(card_path.read_bytes())
    card['kernel']['graph_sha256'] = '0' * 64
    card_path.write_text(json.dumps(card))
    with pytest.raises(ValueError, match='card binding'):
        main()
    for key in ('directory', 'graph_sha256', 'decisions_sha256'):
        del card['kernel'][key]
    card_path.write_text(json.dumps(card))
    with pytest.raises(ValueError, match='card binding'):
        main()


def test_pair_inventory_does_not_match_by_basename():
    with pytest.raises(ValueError, match='unpaired'):
        pairs(['a/x-ceg.json', 'b/x-decisions.json'])


def test_retry_requires_both_original_validation_reports(observed):
    graph, ledger = observed
    bundle = graph.parent
    prefix = graph.name.removesuffix(GRAPH)
    reports = {action: bundle / (prefix + suffix) for action, suffix in (
        ('validate-ceg', '-validation.json'), ('validate-decisions', '-decisions-validation.json'))}
    originals = {action: path.read_text() for action, path in reports.items()}

    def replay(_, action, *args):
        if action in originals:
            return originals[action]
        source = {'export-ceg': graph, 'export-decisions': ledger}[action]
        Path(args[-1]).write_bytes(source.read_bytes())

    assert publish_pair(replay, bundle.parent, prefix)['directory'] == bundle.name
    for action, report in reports.items():
        report.unlink()
        with pytest.raises(ValueError, match='existing bundle'):
            publish_pair(replay, bundle.parent, prefix)
        assert not report.exists()
        report.write_text('{"valid": false}')
        with pytest.raises(ValueError, match='existing bundle'):
            publish_pair(replay, bundle.parent, prefix)
        assert report.read_text() == '{"valid": false}'
        report.write_text(originals[action])


def test_unexplained_digest_error_cannot_be_reissued(observed):
    graph, _ = observed
    with pytest.raises(ValueError, match='unexplained source failure'):
        exports.corrected(graph.read_bytes().replace(b'digest.json', b'other.json'))


def test_bad_edition_pin_does_not_publish(observed, monkeypatch, tmp_path):
    root = tmp_path / "ledger"
    root.mkdir()
    for path in observed:
        (root / path.name).write_bytes(path.read_bytes())
    exports.git(root, 'init', '-q')
    exports.git(root, 'add', '.')
    monkeypatch.setattr(exports, 'SOURCE', exports.git(root, 'write-tree').decode().strip())
    edition = root / exports.EDITION
    edition.parent.mkdir()
    (root / exports.PIN).write_text('0' * 64 + f'  {edition.name}/supersessions.json\n')
    monkeypatch.setattr('sys.argv', ['exports.py', str(root), '--build-edition'])
    with pytest.raises(ValueError, match='edition checksum'):
        main()
    assert not edition.exists()
