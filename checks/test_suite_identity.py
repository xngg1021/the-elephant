"""All native runs must test the same reviewed cases on the same checkout."""
import json
from pathlib import Path

import pytest
import yaml

from checks import native_matrix as suite

ROOT = Path(__file__).resolve().parents[1]


def test_matrix_contract():
    jobs = yaml.safe_load((ROOT/'.github/workflows/tests.yml').read_bytes())['jobs']
    targets = jobs['full']['strategy']['matrix']['include']
    assert sorted(suite.TARGETS) == sorted('{os}-{arch}-{py}'.format(**t) for t in targets)
    step, = [s for s in jobs['full']['steps'] if 'upload-artifact@' in s.get('uses', '')]
    assert step['with']['if-no-files-found'] == 'error'
    assert 'if' not in step and 'continue-on-error' not in step
    assert 'download-artifact@' in str(jobs['test']['steps'])
    assert '--verify-matrix' in jobs['test']['steps'][-1]['run']


def test_require_all_matching_reports(tmp_path, monkeypatch):
    base = [('bot.test_kernel_probes', 'test_a')]
    monkeypatch.setattr(suite, 'BASE_DIGEST', suite.fingerprint(base))
    monkeypatch.setattr(suite, 'BASE_COUNTS', (1, 1))
    ids = base + sorted(suite.changes()[0])
    cases = suite.validate(ids)
    with pytest.raises(ValueError):
        suite.validate([('original', 'test_replaced'), *ids[1:]])
    n, m = suite.reviewed_counts()
    expected = dict(ids=ids, count=n, modules=m, head='1'*40, tree='2'*40, cases=cases)
    for target in suite.TARGETS:
        folder = tmp_path / ('suite-' + target)
        folder.mkdir()
        path = folder / 'suite.json'
        path.write_text(json.dumps(dict(expected, target=target)))
    validate = lambda: suite.verify_matrix(tmp_path, expected['head'], expected['tree'], cases)
    validate()
    for field, wrong in (('count', n+1), ('modules', m+1), ('head', '3'*40), ('tree', '4'*40),
                         ('cases', 'b'*64), ('target', 'duplicate')):
        row = dict(expected, target=target)
        row[field] = wrong
        path.write_text(json.dumps(row))
        with pytest.raises(ValueError):
            validate()
    path.unlink()
    with pytest.raises(ValueError):
        validate()


def test_unanimously_wrong_reports(tmp_path):
    # Agreement is insufficient: even a correct ID digest can travel with false counts.
    for target in suite.TARGETS:
        folder = tmp_path / ('suite-' + target)
        folder.mkdir()
        (folder / 'suite.json').write_text(json.dumps(dict(
            target=target, count=1, modules=1, head='1'*40, tree='2'*40, cases='a'*64)))
    with pytest.raises(ValueError, match='counts'):
        suite.verify_matrix(tmp_path, '1'*40, '2'*40, 'a'*64)


def test_delivery_jobs():
    jobs = yaml.safe_load((ROOT/'.github/workflows/tests.yml').read_bytes())['jobs']
    required = {'full', 'core315'}
    assert set(jobs['test']['needs']) == required
    assert len(jobs['full']['strategy']['matrix']['include']) == 16
    for key in required:
        job = jobs[key]
        assert job['strategy']['fail-fast'] is False and not job.get('continue-on-error')
        assert 'needs.' + key + '.result' in str(jobs['test']['steps'])
    assert len(jobs['core315']['strategy']['matrix']['include']) == 2


def test_match_reviewed_digest():
    ids = [('one', 'test_checked')]
    import hashlib
    expected = hashlib.sha256(json.dumps(ids).encode()).hexdigest()
    assert suite.reviewed_digest(ids, expected) == expected
    with pytest.raises(ValueError):
        suite.reviewed_digest([('one', 'test_other')], expected)
