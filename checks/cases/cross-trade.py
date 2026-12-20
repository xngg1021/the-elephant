"""A valid primary and a withdrawn second source must not authorize a file."""
import json
from pathlib import Path
import sys
import tempfile


def probe(repo, allowed):
    lab = repo / "experiments/cross_trade_lab"
    sys.path[:0] = [str(lab), str(repo / "proto")]
    from fams.authority import Tombstones
    from fams.derived import DerivedRegistry
    from fams.guard import PreActionGuard
    from fams.host import Host, write_doc
    from fams.index import FailureIndex

    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        store = Tombstones(root / "revocations")
        rows = DerivedRegistry(store)
        rows.register("packet", "summary", "primary")
        ref = "other" if allowed else "secondary"
        if (lab / "boundary.py").is_file():
            from boundary import Gate, observe
            gate = Gate(root, "C")
            gate.withdraw(ref)
        else:
            store.revoke(ref, "withdrawn", "reviewer")
        direct = PreActionGuard(FailureIndex(), store, rows).check("dispatch", "packet")
        if direct.action != "allow":
            return False
        dest = root / "delivered"
        if (lab / "boundary.py").is_file():
            outcome = gate.send("packet", ["primary", "secondary"], {"x": 1})
            effects = observe(root, "packet", {"x": 1})
            return (outcome["state"] == ("sent" if allowed else "withdrawn")
                    and effects == ("delivered" if allowed else "absent", int(allowed)))
        # Run the actual unextended primary-only writer in both negative trees.
        writer = Host(lambda p, s: p.write_text(s), lambda s: ["marker"] if "BLOCK" in s else [],
                      authority=store)
        write_doc(writer, dest, "packet", source_ref="packet", source_version=0)
        return dest.exists() == allowed


if __name__ == "__main__":
    path, case, mode = sys.argv[1:]
    passed = probe(Path(path).resolve(), mode == "allow")
    print(json.dumps(dict(case=case, mode=mode, passed=passed), sort_keys=True))
    raise SystemExit(int(not passed))
