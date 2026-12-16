"""Observe batch recovery with a local GitHub double."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch


def observe(tree, allow):
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(tree / "bot"))
    import batch_prep as batch

    if Path(batch.__file__).resolve() != tree / "bot" / (batch.__name__ + ".py"):
        raise RuntimeError("wrong source tree")
    with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
        root = Path(tmp)
        batch.ROOT = root
        issues = []

        def outside(cmd, **kwargs):
            if cmd[0] == sys.executable and Path(cmd[1]).name == "record_digest.py":
                return subprocess.CompletedProcess(cmd, 0)
            if cmd[:2] != ["gh", "api"]:
                raise RuntimeError("unexpected command")
            if cmd[2] == "user":
                result = {"login": "owner"}
            elif "POST" not in cmd:
                result = issues
            else:
                data = (json.loads(kwargs["input"]) if "input" in kwargs else
                        dict(a.split("=", 1) for a in cmd if a.startswith(("title=", "body="))))
                result = dict(data, number=len(issues) + 9, state="open", user={"login": "owner"},
                              html_url="https://github.com/example/project/issues/9")
                issues.append(result)
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(result), stderr="")

        batch._run = outside
        batch.fetch_issue = lambda n: dict(number=n, title="example", labels=[],
                                           state="closed" if n == 3 else "open", author="tester")
        with patch.object(subprocess, "run", outside):
            # The second invocation uses a fresh workspace. A new set must
            # create a new issue, an unchanged set must recover the original.
            for i in range(2):
                batch.STATE_PATH = root / str(i) / "state.json"
                batch.now_utc = lambda: f"2026-12-0{i + 1}T00:00:00Z"
                sys.argv = ["batch_prep", "--numbers", str(1 + i if allow else 1),
                            *(["3"] if i == 0 else []), "--out", str(root / str(i) / "batches")]
                if batch.main() != 0:
                    raise RuntimeError("batch preparation failed")
            recovered = json.loads(batch.STATE_PATH.read_bytes())["batches"]
            if not allow:
                locator = "bot/batches/batch-20261201T000000Z.md"
                if (f"`{locator}`" not in issues[0]["body"] or not (root / locator).is_file()
                        or (root / locator).read_bytes() != (root / "1/batches/latest.md").read_bytes()):
                    return False
                # The recorder is doubled in this probe; exercise indexed export
                # separately from the real ARK verification in the publication test.
                export = root / "indexed"
                sys.argv[-1] = str(export)
                with patch.object(batch, "verify_record", return_value=None):
                    if batch.main() != 0:
                        return False
                source = root / "1/batches"
                if ({p.name: p.read_bytes() for p in export.glob("*")}
                        != {p.name: p.read_bytes() for p in source.iterdir()}):
                    return False
                # Either file can survive a stopped write. A conflicting retry
                # must leave the missing companion available to the original.
                batch.now_utc = lambda: "2026-12-01T00:00:00Z"
                sys.argv = ["batch_prep", "--numbers", "2", "--no-issue", "--out", str(root / "bot/batches")]
                for ext in (".json", ".md"):
                    missing = (root / locator).with_suffix(ext)
                    original = missing.read_bytes()
                    missing.unlink()
                    try:
                        batch.main()
                    except RuntimeError as exc:
                        if "conflicting batch input" not in str(exc) or missing.exists():
                            return False
                    else:
                        return False
                    missing.write_bytes(original)
            return len(issues) == 1 + int(allow) and str(9 + int(allow)) in recovered


if __name__ == "__main__":
    repo, case, mode = sys.argv[1:]
    if case != "batch-publication" or mode not in {"regression", "deny", "allow"}:
        raise SystemExit("expected REPO batch-publication {regression,deny,allow}")
    passed = observe(Path(repo).resolve(), mode == "allow")
    print(json.dumps({"case": case, "mode": mode, "passed": passed}, sort_keys=True))
    raise SystemExit(int(not passed))
