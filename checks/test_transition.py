"""The new import protocol must not relax ordinary fixes."""
from pathlib import Path
import subprocess

import pytest
from kernel import merge_receipt as receipt
from kernel.transition import GROUPS, RETIRED


def test_migration_inventory_is_explicit():
    paths = [p for group in GROUPS.values() for p in group]
    assert len(paths) == len(set(paths)) == 27
    assert RETIRED == {'kernel/receipts.json', 'kernel/engine-manifest.txt'}
    assert RETIRED <= set(paths)


def test_new_capability_and_unknown_missing_source_are_distinct(tmp_path):
    subprocess.run(['git','init','-q',str(tmp_path)], check=True)
    subprocess.run(['git','-C',str(tmp_path),'-c','user.name=t','-c','user.email=t@example.invalid',
                    'commit','-qm','fixture','--allow-empty'], check=True)
    spec = {'source':'kernel/merge_receipt.py','also':['.github/workflows/replay.yml']}
    kind, stages = receipt.protocol(tmp_path, 'HEAD', 'replay-selection', spec, 'inventory-transition')
    assert kind == 'introduction'
    assert stages == {'merged': (True, 'deny'), 'allowed': (True, 'allow')}
    assert receipt.protocol(tmp_path, 'HEAD', 'unknown', spec, 'regression') == ('regression', receipt.STAGES)


def test_policy_diagnostic_never_claims_a_fix():
    args = (Path('.'), 'HEAD', 'required-instruments', {'source':'bot/backlog_watch.py', 'finding':'P2-01'})
    kind, stages = receipt.protocol(*args, 'inventory-transition')
    assert kind == 'policy-observation' and stages['merged'] == (False, 'regression')
    assert receipt.protocol(*args, 'regression') == ('regression', receipt.STAGES)


def test_removed_pin_rejected_even_for_covered_source(monkeypatch):
    def fake(repo, action, *args):
        if action == 'ls-tree':
            return b'present'
        return (receipt.sha(b'a')+'  sample\n').encode() if args[0] == 'old:sheet' else b''
    monkeypatch.setattr(receipt, 'git', fake)
    with pytest.raises(ValueError, match='removed pin'):
        receipt.check_pin_delta('.', 'old','new','sheet', {'sample'})

def test_ported_probe_cannot_sponsor_an_unrelated_source():
    for key in ('verify-summary', 'batch-retry', 'required-instruments', 'main-rules'):
        assert receipt.protocol('.', 'HEAD', key, {'source':'other.py'}, 'inventory-transition') == (
            'regression', receipt.STAGES)


def test_unsupported_receipt_shape_fails_before_loading_merge(tmp_path):
    (tmp_path/'receipt.json').write_bytes(b'{"schema":1}')
    with pytest.raises(ValueError, match='original verifier'):
        receipt.verify(tmp_path, tmp_path)
