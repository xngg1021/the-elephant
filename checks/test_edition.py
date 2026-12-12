import subprocess

import pytest

from kernel import exports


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
    pin.write_bytes(exports.expected_pin())
    accepted = commit()
    (tmp_path / 'state').write_bytes(b'advanced')
    assert exports.locate(tmp_path, commit()) == accepted
    pin.write_bytes(b'damaged')
    with pytest.raises(ValueError, match='no matching edition'):
        exports.locate(tmp_path, commit())


def test_bad_edition_pin_does_not_publish(tmp_path, monkeypatch):
    monkeypatch.setattr(exports, 'source_tree', lambda root, rev: {'item-ceg.json': 'g', 'item-decisions.json': 'd'})
    monkeypatch.setattr(exports, 'git', lambda root, *args: b'{}')
    monkeypatch.setattr(exports, 'corrected', lambda raw: (raw, [], []))
    monkeypatch.setattr(exports.ark, 'validate_bytes', lambda *args: {})
    for suffix in ('ceg', 'decisions'):
        (tmp_path / f'item-{suffix}.json').write_bytes(b'{}')
    (tmp_path / exports.PIN).parent.mkdir()
    (tmp_path / exports.PIN).write_bytes(b'incorrect')
    with pytest.raises(ValueError, match='edition checksum'):
        exports.source_edition(tmp_path, True)
    assert not (tmp_path / exports.EDITION).exists()
