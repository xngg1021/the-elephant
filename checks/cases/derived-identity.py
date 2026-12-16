"""Migration may merge revocations, not distinct payloads under one ref."""
import json
from pathlib import Path
import sys
import tempfile


def observe(root, allow):
    sys.path.insert(0, str(root / 'proto'))
    from fams.authority import Tombstones
    from fams.derived import DerivedRegistry

    with tempfile.TemporaryDirectory() as directory:
        store = Tombstones(Path(directory) / 'revocations')
        if not hasattr(store, 'transaction'):  # Before durable registries.
            return False
        old = DerivedRegistry(store).register('x', 'summary', 'p', label='old')
        pending = DerivedRegistry()
        new = pending.register('x', 'summary', 'p', label='old' if allow else 'new')
        try:
            pending.revoke_with(store, 'other', 'test', 'local')
        except ValueError:
            return (not allow and pending.rows() == [new] and not store.rows()
                    and DerivedRegistry(store).rows() == [old])
        return allow and pending.authority is store and pending.rows() == [old]


if __name__ == '__main__':
    repo, case, mode = sys.argv[1:]
    passed = observe(Path(repo).resolve(), mode == 'allow')
    print(json.dumps(dict(case=case, mode=mode, passed=passed), sort_keys=True))
    raise SystemExit(int(not passed))
