"""Observe publication intent with a local GitHub double."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch


def observe(tree, allow):
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(tree / "bot"))
    import gate_post as gate

    if Path(gate.__file__).resolve() != tree / "bot" / (gate.__name__ + ".py"):
        raise RuntimeError("wrong source tree")
    with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
        root = Path(tmp)
        gate.ROOT = root
        draft = root / "draft"
        draft.write_bytes(b"review")
        records, posts = [], []
        permalink = "https://github.com/example/project/issues/7#issuecomment-8"

        def measure(path, *inputs):
            if not path.read_bytes().startswith(b"review"):
                raise RuntimeError("wrong measured body")
            return ({}, {}) if inputs else {}  # old and new checker interfaces

        def publish(*args):
            posts.append(args)
            return permalink

        gate.measure = measure
        gate.kernel_record = lambda *args: records.append(args)
        gate.publish = publish
        with patch.dict("os.environ", ELEPHANT_PROCESS_MAP=str(draft)):
            sys.argv = ["gate_post", str(draft), "--repo", "example/project", "--issue", "7"]
            if allow:
                sys.argv.append("--post")
            if gate.main() != 0:
                raise RuntimeError("publisher failed")
            return len(records) == len(posts) == int(allow)


if __name__ == "__main__":
    repo, case, mode = sys.argv[1:]
    if case != "publication-state" or mode not in {"regression", "deny", "allow"}:
        raise SystemExit("expected REPO publication-state {regression,deny,allow}")
    passed = observe(Path(repo).resolve(), mode == "allow")
    print(json.dumps({"case": case, "mode": mode, "passed": passed}, sort_keys=True))
    raise SystemExit(int(not passed))
