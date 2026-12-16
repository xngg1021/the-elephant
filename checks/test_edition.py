import json
import subprocess

import pytest

from kernel import exports
from checks.delivery import check_delivery


def test_edition_is_content_bound(tmp_path):
    def git(*args):
        return subprocess.check_output(['git', '-C', str(tmp_path), *args]).decode().strip()

    def commit():
        git('add', '.')
        git('-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-qm', 'fixture')
        return git('rev-parse', 'HEAD')

    git('init', '-q')
    pin = tmp_path / exports.PIN
    pin.parent.mkdir()
    pin.write_text('unexpected', encoding='utf-8')
    before = commit()
    with pytest.raises(ValueError, match='no matching edition'):
        exports.locate(tmp_path, before)
    with pytest.raises(ValueError, match='no matching edition'):
        check_delivery(tmp_path, before, tmp_path)
    assert not (tmp_path / 'ledger').exists()
    pin.write_bytes(exports.expected_pin())
    accepted = commit()
    (tmp_path / 'state').write_bytes(b'advanced')
    assert exports.locate(tmp_path, commit()) == accepted
    pin.write_bytes(b'damaged')
    with pytest.raises(ValueError, match='no matching edition'):
        exports.locate(tmp_path, commit())
    pin.write_bytes(exports.expected_pin())
    assert exports.locate(tmp_path, commit()) == accepted


def test_bad_edition_pin_does_not_publish(tmp_path, monkeypatch):
    # Exercise the real binary Git reader, including the same blob twice.
    subprocess.check_call(['git', 'init', '-q', str(tmp_path)])
    oid = subprocess.check_output(['git', '-C', str(tmp_path), 'hash-object', '-w', '--stdin'],
                                  input=b'{}').decode('ascii').strip()
    monkeypatch.setattr(exports, 'source_tree', lambda root, rev: {'item-ceg.json': oid, 'item-decisions.json': oid})
    monkeypatch.setattr(exports, 'corrected', lambda raw: (raw, [], []))
    monkeypatch.setattr(exports.ark, 'validate_bytes', lambda *args: {})
    for suffix in ('ceg', 'decisions'):
        (tmp_path / f'item-{suffix}.json').write_bytes(b'{}')
    (tmp_path / exports.PIN).parent.mkdir()
    (tmp_path / exports.PIN).write_bytes(b'incorrect')
    with pytest.raises(ValueError, match='edition checksum'):
        exports.source_edition(tmp_path, True)
    assert not (tmp_path / exports.EDITION).exists()


def test_site_checks_the_exact_ledger_before_upload():
    from pathlib import Path
    import yaml
    doc = yaml.safe_load((Path(__file__).resolve().parents[1]/'.github/workflows/site.yml').read_bytes())
    steps = doc['jobs']['build']['steps']
    verify, = [i for i,s in enumerate(steps) if 'checks.delivery' in s.get('run','')]
    render, = [i for i,s in enumerate(steps) if 'render_site.py --ledger' in s.get('run','')]
    upload, = [i for i,s in enumerate(steps) if 'upload-pages-artifact' in s.get('uses','')]
    assert verify < render < upload and 'if' not in steps[verify]
    assert steps[verify]['env']['OPS'] == '${{ steps.tip.outputs.ops }}'
    assert '"$OPS"' in steps[verify]['run'] and 'ledger-tip' in steps[verify]['run']
    assert 'render_site.py --ledger _ops_state' in steps[render]['run']
    assert any(s.get('with',{}).get('fetch-depth')==0 for s in steps[:verify])

    # The preview must render the checked tip too, even after the first edition.
    job = yaml.safe_load((Path(__file__).resolve().parents[1]/'.github/workflows/edition.yml').read_bytes())
    script, = [s['run'] for s in job['jobs']['ledger']['steps'] if 'checks.delivery' in s.get('run', '')]
    assert 'render_site.py --ledger "$RUNNER_TEMP/ledger-tip"' in script
    assert 'kernel/exports.py "$ledger" --build-edition' in script


@pytest.mark.parametrize('fault', ['none', 'historical', 'tip-pair', 'tip-bundle'])
def test_delivery_checks_both_snapshots(tmp_path, monkeypatch, fault):
    repo = tmp_path / 'engine'
    repo.mkdir()

    def git(*args):
        return exports.git(repo, *args)

    git('init', '-q')
    git('config', 'core.autocrlf', 'true')  # Pre-attributes history on a CRLF seat.
    git('config', 'user.name', 'Test')
    git('config', 'user.email', 'test@example.invalid')
    pin = repo / exports.PIN
    pin.parent.mkdir()
    pin.write_bytes(exports.expected_pin())
    graph = repo / 'original-ceg.json'
    graph.write_bytes(b'{}\n')
    (repo / 'original-decisions.json').write_bytes(b'{}\n')
    orphan = repo / 'incomplete-ceg.json'
    if fault == 'historical':
        orphan.write_bytes(b'{}\n')
    adapter = repo / 'bot/bundles.py'
    adapter.parent.mkdir()
    adapter.with_name('__init__.py').touch()
    # The publish adapter is optional in the standalone candidate. Exercise its
    # CLI contract without depending on the sibling candidate in this test.
    adapter.write_bytes(b'import pathlib, sys\np = pathlib.Path(sys.argv[1]) / "card"\n'
                        b'if p.read_bytes() != b"ok\\n": sys.exit(3)\n')
    card = repo / 'bot/receipts/card'
    card.parent.mkdir()
    card.write_bytes(b'ok\n')
    git('add', '.')
    git('commit', '-qm', 'edition')
    historical = git('rev-parse', 'HEAD').decode().strip()
    (repo / 'state').touch()
    orphan.unlink(missing_ok=True)  # Tip is healthy in the historical failure case.
    if fault == 'tip-pair':
        (repo / 'new-ceg.json').write_bytes(b'broken JSON\n')
        (repo / 'new-decisions.json').write_bytes(b'{}\n')
    if fault == 'tip-bundle':
        card.write_bytes(b'damaged\n')
    git('add', '.')
    git('commit', '-qm', 'advanced')
    tip = git('rev-parse', 'HEAD').decode().strip()

    # Substitute only the immutable source fixture; inventory and validation of
    # later exports still run through the production final-byte verifier.
    seen = []

    def source_edition(folder, build):
        oid = exports.git(folder, 'rev-parse', 'HEAD').decode().strip()
        seen.append(oid)
        assert (folder / exports.PIN).read_bytes() == exports.expected_pin()
        assert (folder / graph.name).read_bytes() == b'{}\n'
        return ['original'], 0

    monkeypatch.setattr(exports, 'source_edition', source_edition)
    if fault == 'none':
        check_delivery(repo, 'HEAD', tmp_path)
    elif fault == 'tip-bundle':
        with pytest.raises(subprocess.CalledProcessError) as error:
            check_delivery(repo, 'HEAD', tmp_path)
        assert error.value.returncode == 3
    elif fault == 'tip-pair':
        with pytest.raises(json.JSONDecodeError):
            check_delivery(repo, 'HEAD', tmp_path)
    else:
        with pytest.raises(ValueError, match='unpaired exports'):
            check_delivery(repo, 'HEAD', tmp_path)
    assert seen == ([historical] if fault == 'historical' else [historical, tip])
