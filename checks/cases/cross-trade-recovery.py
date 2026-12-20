"""Two dispatches without an acknowledgement must have exactly one effect."""
import json
from pathlib import Path
import sys
import tempfile


def observe(root, allowed):
    lab = root / "experiments/cross_trade_lab"
    sys.path[:0] = [str(lab), str(root / "proto")]
    attempts = 1 if allowed else 2
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        if (lab / "boundary.py").is_file():
            from boundary import Gate, observe as receipts
            results = [Gate(folder, "C").send("item", ["primary"], {})["state"] for _ in range(attempts)]
            return (results == ["sent", "recovered"][:attempts]
                    and receipts(folder, "item", {}) == ("delivered", 1))
        from fams.host import Host, write_doc
        from fams.authority import Tombstones
        for i in range(attempts):
            host = Host(lambda path, text: path.write_text(text),
                        lambda s: ["marker"] if "BLOCK" in s else [],
                        authority=Tombstones(folder / "revocations"))
            write_doc(host, folder / f"{i}.out", "{}", source_ref="item", source_version=0)
        return len(list(folder.glob("*.out"))) == 1


if __name__ == "__main__":
    repo, key, mode = sys.argv[1:]
    passed = observe(Path(repo).resolve(), mode == "allow")
    print(json.dumps(dict(case=key, mode=mode, passed=passed), sort_keys=True))
    raise SystemExit(int(not passed))
