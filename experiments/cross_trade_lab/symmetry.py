"""Test the primary recheck under cooperating and out-of-band withdrawals.

Each child finishes after the first policy decision and before the sender can
enter its write callback. D's initial permission is a host decision only.
C-all is an additional host adapter, not an assertion about stock FAMS.
"""
import json
from pathlib import Path
import subprocess
import sys
import time

from boundary import Gate, encode, observe, save


VARIANTS = ("C", "D", "C-repeat", "D-repeat", "C-all")
SOURCES = ("primary", "secondary")
TARGETS = ("none", "unrelated", *SOURCES)


class AllSourcesGate(Gate):
    """One adapter per dispatch, leaving the frozen guard and registry intact."""

    def __init__(self, root):
        super().__init__(root, "C")

    def send(self, key, refs, payload, after_policy=None, crash=False):
        from copy import copy
        from fams.authority import Tombstones
        sources = tuple(dict.fromkeys(refs))
        if not sources or not all(isinstance(r, str) and r for r in sources):
            raise ValueError("source identity required")

        class BoundWriter(Tombstones):
            def revoked_in(self, db, ref):
                # Called by writable() under BEGIN IMMEDIATE. No second connection.
                check = super().revoked_in
                return check(db, ref) or (ref == key and any(check(db, r) for r in sources))

        scoped = copy(self)
        scoped.store = BoundWriter(self.store.path)
        # The existing marker lock covers all sources from cooperating hosts.
        return Gate.send(scoped, key, [*sources, sources[0]], payload, after_policy, crash)


def sender(root, variant, refs):
    return AllSourcesGate(root) if variant == "C-all" else Gate(root, variant[0])


def dispatch(root, variant, refs, pause=None):
    gate = sender(root, variant, refs)
    result = gate.send("order", refs, {}, pause)
    status, writes = observe(root, "order", {})
    return dict(result, observed=status, writes=writes, native=gate.native)


def child(root, variant, operation, target, refs):
    if operation == "retry":
        again = dispatch(root, variant, refs)
        independent = sender(root, variant, refs)
        sent = independent.send("other", ["independent"], {})
        assert sent["state"] == "sent" and observe(root, "other", {}) == ("delivered", 1)
        return again
    if target != "none":
        if operation == "host":
            Gate(root, variant[0]).withdraw(target)
        elif operation == "direct":
            # No host marker. This is an external authority writer even in D,
            # where the sender never imports the FAMS package.
            sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "proto"))
            from fams.authority import Tombstones
            Tombstones(root / "revocations").revoke(target, "withdrawn", "source-owner")
        else:
            raise ValueError(operation)
    return time.monotonic_ns()


def trial(root, variant, operation, target):
    root.mkdir(parents=True)
    refs = list(SOURCES)
    if variant.endswith("-repeat") or variant == "C-all":
        refs.append(refs[0])
    request = dict(variant=variant, operation=operation, target=target, refs=refs)
    save(root / "request.json", encode(request))

    def fresh(mode):
        raw = subprocess.check_output([sys.executable, str(Path(__file__).resolve()),
                                       str(root), mode], timeout=15)
        return json.loads(raw)

    def barrier():
        # Synchronous child exit makes the interleaving independent of sleeps.
        completed.append(fresh(operation))

    completed = []
    first = dispatch(root, variant, refs, barrier)
    ticks = dict(first["trace"])
    assert first["policy"] == "allow" and len(completed) == 1
    assert ticks["policy"] <= completed[0] <= ticks["barrier_released"] <= ticks["supplementary_check"]
    if first["writes"]:
        assert ticks["supplementary_check"] <= ticks["callback"] <= ticks["replaced"]
    else:
        assert "callback" not in ticks and first["state"] == "withdrawn"
    retry = fresh("retry")
    assert retry["writes"] == first["writes"]
    assert observe(root, "order", {}) == (first["observed"], first["writes"])
    assert observe(root, "other", {}) == ("delivered", 1)
    save(root / "observations.json", encode(dict(first=first, withdrawal_done=completed[0],
                                                 retry=retry, independent_writes=1)))
    return first["writes"], retry["state"]


def run(folder: Path):
    """All files are synthetic. The summary indexes writes by TARGETS in order."""
    folder.mkdir(parents=True)
    rows = {}
    for variant in VARIANTS:
        rows[variant] = {}
        for operation in ("host", "direct"):
            pairs = [trial(folder / variant / operation / target, variant, operation, target)
                     for target in TARGETS]
            writes, retried = zip(*pairs)
            assert writes[:2] == (1, 1)
            assert retried[:2] == ("recovered", "recovered")
            rows[variant][operation] = dict(writes=list(writes), retry=list(retried))
    return dict(targets=list(TARGETS), variants=rows)


if __name__ == "__main__":
    folder, command = sys.argv[1:]
    root = Path(folder)
    saved = json.loads((root / "request.json").read_bytes())
    print(encode(child(root, saved["variant"], command, saved["target"], saved["refs"])))
