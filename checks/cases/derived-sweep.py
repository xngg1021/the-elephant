"""A swept source stays closed to new children; independent work can continue."""
import json
from pathlib import Path
import sys
import tempfile


def observe(root, allow):
    sys.path.insert(0, str(root / 'proto'))
    from fams.authority import RevokedWrite, Tombstones
    from fams.derived import DerivedRegistry

    with tempfile.TemporaryDirectory() as folder:
        store = Tombstones(Path(folder) / 'tombs')
        # The legacy tree only has the in-memory registry. Exercise it too.
        durable = hasattr(store, 'transaction')
        reg = DerivedRegistry(store) if durable else DerivedRegistry()
        reg.register('card', 'summary', 'source')
        reg.register('leaf', 'embedding', 'card')
        if reg.sweep('source') != 2 or reg.sweep('source') != 2:
            return False
        if durable:
            reg = DerivedRegistry(store)
        if not reg.is_revoked('leaf'):
            return False
        try:
            reg.register('late', 'profile', 'other' if allow else 'source')
        except RevokedWrite:
            if allow or not reg.is_revoked('source') or len(reg.rows()) != 2:
                return False
            reg.revoke_with(store, 'source', 'retired', 'reviewer')
            return store.rows() == [{'ref': 'source', 'reason': 'retired', 'origin': 'reviewer'}]
        return allow and not reg.is_revoked('late')


if __name__ == '__main__':
    repo, case, mode = sys.argv[1:]
    passed = observe(Path(repo).resolve(), mode == 'allow')
    print(json.dumps(dict(case=case, mode=mode, passed=passed), sort_keys=True))
    raise SystemExit(int(not passed))
