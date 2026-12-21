"""A secondary receipt omitted from a handoff must not escape withdrawal."""
from pathlib import Path
import json
import sys
import tempfile


def check(root, allowed):
    lab = root / "experiments/cross_trade_lab"
    sys.path[:0] = [str(lab), str(root / "proto")]
    from fams.authority import Tombstones
    from symmetry import AllSourcesGate
    from boundary import observe
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        request = {"key": "memo/probe", "refs": ["source", "receipt"], "payload": {"case": "probe"}}
        offered = request if allowed else dict(request, refs=["source"])
        Tombstones(folder / "revocations").revoke("receipt" if not allowed else "other", "withdrawn", "reviewer")
        if (lab / "claim_release.py").is_file():
            from claim_release import dispatch
            result = dispatch(folder, "bound", request, offered)
        else:
            result = AllSourcesGate(folder).send(offered["key"], offered["refs"], offered["payload"])
        observed = observe(folder, request["key"], request["payload"])
        return (result["state"] == ("sent" if allowed else "incomplete")
                and observed == (("delivered", 1) if allowed else ("absent", 0)))


if __name__ == "__main__":
    repo, case, mode = sys.argv[1:]
    passed = check(Path(repo).resolve(), mode == "allow")
    print(json.dumps(dict(case=case, mode=mode, passed=passed), sort_keys=True))
    raise SystemExit(int(not passed))
