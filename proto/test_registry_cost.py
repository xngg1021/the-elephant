"""Deterministic cost and behavior controls for the FAMS public operations."""
from contextlib import contextmanager
import os
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fams.authority import RevokedWrite, Tombstones
from fams.derived import DerivedRegistry


class MeteredStore(Tombstones):
    @contextmanager
    def transaction(self):
        with super().transaction() as db:
            # Count VM instructions, including those inside recursive CTEs. A
            # statement counter alone misses a complete ancestor walk per row.
            db.set_progress_handler(self.tick, 1)
            try:
                yield db
            finally:
                db.set_progress_handler(None, 0)

    steps = 0

    def tick(self):
        self.steps += 1
        return 0


def test_durable_rows_chain_work(tmp_path):
    def cost(n):
        store = MeteredStore(tmp_path / str(n))
        registry = DerivedRegistry(store)
        for i in range(1, n + 1):
            registry.register(str(i), 'summary', str(i - 1))
        registry.register('live', 'profile', 'independent')
        store.revoke('0', 'stale', 'test')  # no materialized sweep flags
        store.steps = 0
        python_lines = 0
        package = str(Path(__file__).resolve().parent / 'fams') + os.sep

        def trace(frame, event, arg):
            nonlocal python_lines
            if not frame.f_code.co_filename.startswith(package):
                return None
            if event == 'line':
                python_lines += 1
            return trace

        previous = sys.gettrace()
        try:
            sys.settrace(trace)
            rows = registry.rows()
        finally:
            sys.settrace(previous)
        assert [(r['ref'], r['revoked']) for r in rows] == [
            *((str(i), True) for i in range(1, n + 1)), ('live', False)]
        return store.steps, python_lines

    small, large = cost(32), cost(128)
    # Quadrupling the output allows indexing/sorting overhead, not 16x work.
    for name, before, after in zip(('SQLite instructions', 'Python lines'), small, large):
        assert after <= 7 * before + 256, (name, before, after)


def test_rows_cycles_and_legacy_policy(tmp_path):
    class Legacy(Tombstones):
        def revoked_in(self, db, ref):
            return ref == 'policy' or super().revoked_in(db, ref)

    for store_type in (Tombstones, Legacy):
        store = store_type(tmp_path / store_type.__name__)
        reg = DerivedRegistry(store)
        for child, parent in [('a', 'b'), ('b', 'a'), ('leaf', 'b'), ('policy', 'live')]:
            reg.register(child, 'summary', parent)
        expected = [False, False, False, store_type is Legacy]
        assert [r['revoked'] for r in reg.rows()] == expected
        store.revoke('a', 'retired', 'test')
        assert [r['revoked'] for r in reg.rows()] == [True, True, True, expected[-1]]


@pytest.mark.parametrize('shape', ['chain', 'star'])
def test_memory_sweep_work(shape):
    class Ref(str):
        comparisons = 0
        __hash__ = str.__hash__

        def __eq__(self, other):
            Ref.comparisons += 1
            return super().__eq__(other)

    n = 192
    reg = DerivedRegistry()
    for i in range(1, n + 1):
        reg.register(Ref(str(i)), 'summary', Ref(str(i - 1 if shape == 'chain' else 0)))
    reg.register(Ref('other'), 'summary', Ref('independent'))
    Ref.comparisons = 0
    assert reg.sweep(Ref('0')) == n
    # Count key comparisons, not the representation or order of the frontier.
    assert Ref.comparisons <= 24 * n, (shape, Ref.comparisons, n)
    assert [r['revoked'] for r in reg.rows()] == [True] * n + [False]


@pytest.mark.parametrize('backend', ['memory', 'sqlite'])
def test_registry_snapshots_and_revocation(tmp_path, backend):
    store = Tombstones(tmp_path / 'events')
    reg = DerivedRegistry(store if backend == 'sqlite' else None)
    note = {'values': [1]}
    receipt = reg.register('branch', 'summary', 'root', note=note)
    reg.register('leaf', 'embedding', 'branch')
    reg.register('keep', 'profile', 'other')
    for value in (note, receipt['note'], reg.rows()[0]['note'], reg.rows_for('root')[0]['note']):
        value['values'].append(2)
    assert reg.rows_for('root')[0]['note'] == {'values': [1]}
    assert reg.sweep('root') == reg.sweep('root') == 2
    assert [(r['ref'], r['revoked']) for r in reg.rows()] == [
        ('branch', True), ('leaf', True), ('keep', False)]
    with pytest.raises(RevokedWrite):
        reg.register('late', 'summary', 'leaf')
    # In the memory case this migrates the swept branch. Only the explicit
    # revocation is attributed; reopening must preserve both kinds of state.
    assert reg.revoke_with(store, 'other', 'reason', 'test') == 1
    reopened = DerivedRegistry(Tombstones(store.path))
    assert reopened.authority.rows() == [dict(ref='other', reason='reason', origin='test')]
    assert [(r['ref'], r['revoked']) for r in reopened.rows()] == [
        ('branch', True), ('leaf', True), ('keep', True)]
    assert reopened.rows_for('root')[0]['note'] == {'values': [1]}
    with pytest.raises(RevokedWrite):
        reopened.register('late', 'summary', 'root')
    assert reopened.register('fresh', 'summary', 'independent')['revoked'] is False


@pytest.mark.parametrize('hook', ['_revoked', 'revoked_with_snapshot'])
def test_policy_can_override_bulk_propagation(tmp_path, hook):
    visited = []

    def override(self, db, ref, *args):
        assert db.in_transaction
        visited.append(ref)
        return ref == 'parent'

    store = Tombstones(tmp_path / 'state')
    reg = DerivedRegistry(store)
    reg.register('parent', 'summary', 'root')
    reg.register('child', 'summary', 'parent')
    store.revoke('child', 'retired', 'test')
    policy = type('CustomPolicy', (Tombstones,), {hook: override})(store.path)
    assert [r['revoked'] for r in DerivedRegistry(policy).rows()] == [True, False]
    assert visited == ['parent', 'child']


def test_filtered_reads_do_not_parse_other_payloads(tmp_path):
    store = Tombstones(tmp_path / 'state')
    reg = DerivedRegistry(store)
    reg.register('entry', 'summary', 'here')
    with store.transaction() as db:
        db.execute("INSERT INTO derived VALUES ('other', 'elsewhere', 'invalid JSON', 0)")
    assert reg.rows_for('missing') == []
    assert [r['ref'] for r in reg.rows_for('here')] == ['entry']
