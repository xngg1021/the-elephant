"""Ordinary regression probes. Run the same probe bytes against each Git tree."""
from __future__ import annotations

import json
from pathlib import Path
import sys


def detached_write(normal):
    from fams.concurrency import VersionedStore
    returned = ["first"]
    store = VersionedStore([])
    generation, result = store.write(0, lambda data: returned)
    if not normal:
        returned.append("later")
        result.append("separate")
    return generation == 1 and store.read() == (1, ["first"])


def stack_line(normal):
    from fams.index import FailureIndex
    index = FailureIndex()
    original = "FileNotFoundError: Errno 2 in task.py, line 42"
    index.add(original, "restore input", "owner", "case")
    query = original if normal else original.replace("line 42", "line 43")
    return [r["ref"] for r in index.search(query)] == ["case"]


if __name__ == "__main__":
    repo, case, mode = sys.argv[1:]
    sys.path.insert(0, str(Path(repo).resolve() / "proto"))
    probe = {"detached-write": detached_write, "stack-line": stack_line}[case]
    passed = probe(mode == "allow")
    print(json.dumps({"case": case, "mode": mode, "passed": passed}, sort_keys=True))
    raise SystemExit(0 if passed else 1)
