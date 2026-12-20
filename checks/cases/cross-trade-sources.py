"""A withdrawal written only to the authority must reach the final callback boundary."""
from pathlib import Path
import json
import sys
import tempfile


def check(root, allowed):
    lab = root / "experiments/cross_trade_lab"
    sys.path[:0] = [str(lab), str(root / "proto")]
    from fams.authority import Tombstones
    from fams.derived import DerivedRegistry
    from fams.index import FailureIndex
    from fams.guard import PreActionGuard
    from fams.host import Host, write_doc

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        authority = Tombstones(folder / "revocations")

        def retire():
            authority.revoke("other" if allowed else "quote", "retired", "owner")

        if (lab / "symmetry.py").is_file():
            from symmetry import AllSourcesGate
            from boundary import observe
            gate = AllSourcesGate(folder)
            status = gate.send("delivery/lot@3", ["job@3", "quote"], {}, retire)
            return (status["policy"] == "allow"
                    and status["state"] == ("sent" if allowed else "withdrawn")
                    and observe(folder, "delivery/lot@3", {})[1] == int(allowed))
        records = DerivedRegistry(authority)
        records.register("delivery/lot@3", "summary", "job@3")
        guard = PreActionGuard(FailureIndex(), authority, records)
        if guard.check("dispatch", "delivery/lot@3").action != "allow":
            return False
        retire()
        dest = folder / "sent"
        host = Host(lambda p, t: p.write_text(t), lambda t: ["marker"] if "BLOCK" in t else [],
                    authority=authority)
        write_doc(host, dest, "{}", source_ref="delivery/lot@3", source_version=0)
        return dest.exists() == allowed


if __name__ == "__main__":
    repo, case, mode = sys.argv[1:]
    passed = check(Path(repo).resolve(), mode == "allow")
    print(json.dumps(dict(case=case, mode=mode, passed=passed), sort_keys=True))
    raise SystemExit(int(not passed))
