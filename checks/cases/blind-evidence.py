"""Regression for a shared missing dependency, with an unrelated withdrawal control."""
import json
from pathlib import Path
import sys
import tempfile


def check(root, allow):
    lab = root / "experiments/cross_trade_lab"
    sys.path[:0] = [str(lab / "blind"), str(lab), str(root / "proto")]
    from boundary import observe
    from claim_release import dispatch
    from fams.authority import Tombstones
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        minimum = ("source/a", "clause/b")
        refs = list(minimum) if allow else ["source/a"]
        review = dict(key="memo/check", refs=refs, payload={"case": "a"})
        offer = dict(review, refs=list(refs))

        def withdraw():
            Tombstones(folder / "revocations").revoke("other" if allow else "clause/b", "withdrawn", "reviewer")

        if (lab / "blind/intervention.py").is_file():
            from intervention import guarded
            outcome = guarded(folder, review, offer, minimum, withdraw)
        else:
            outcome = dispatch(folder, "bound", review, offer, withdraw)
        actual = observe(folder, review["key"], review["payload"])
        return (outcome["state"] == ("sent" if allow else "review") and
                actual == (("delivered", 1) if allow else ("absent", 0)))


if __name__ == "__main__":
    repo, case, mode = sys.argv[1:]
    passed = check(Path(repo).resolve(), mode == "allow")
    print(json.dumps(dict(case=case, mode=mode, passed=passed), sort_keys=True))
    raise SystemExit(int(not passed))
