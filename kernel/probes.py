"""Ordinary regression probes. Run the same probe bytes against each Git tree."""
from __future__ import annotations

from contextlib import redirect_stdout, redirect_stderr
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace


def detached_write(normal):
    from fams.concurrency import VersionedStore
    returned = ["first"]
    store = VersionedStore([])
    generation, result = store.write(0, lambda data: returned)
    if not normal:
        returned.append("later")
        result.append("separate")
    return generation == 1 and store.read() == (1, ["first"])


def fuzzy_overlap(root, normal):
    from runpy import run_path
    core = run_path(str(Path(root) / "conversions/54572-fuzzy-guard/fuzzy_guard_core.py"))
    text = "  a\n  a\n-\n  a\n  a\n" if normal else "  a\n  a\n  a\n"
    spans = core["find_whitespace_only_matches"](text, "a\na")
    return spans == ([(0, 7), (10, 17)] if normal else [])


def stack_line(normal):
    from fams.index import FailureIndex
    index = FailureIndex()
    original = "FileNotFoundError: Errno 2 in task.py, line 42"
    index.add(original, "restore input", "owner", "case")
    query = original if normal else original.replace("line 42", "line 43")
    return [r["ref"] for r in index.search(query)] == ["case"]


def comment_pages(normal):
    import backlog_watch
    count = 102 if normal else 1027
    def fetch(cmd):
        page = int(cmd[-1].rsplit("=", 1)[1])
        return SimpleNamespace(stdout=json.dumps([{"id": n} for n in range((page-1)*100, min(page*100, count))]))
    backlog_watch._run = fetch
    rows = backlog_watch._comments_all("sample/project", 1)
    return len(rows) == count and rows[-1]["id"] == count - 1


def reported_evidence(normal):
    import batch_prep
    issue = {"number": 1, "title": "a queue update", "kind": "issue", "labels": [], "author": "contributor",
             "body": "## Steps to reproduce\nOpen a document." if normal else "## Expected behavior\nAn empty queue."}
    assessment = batch_prep.assess(issue)
    return assessment["has_repro"] if normal else not assessment["has_repro"] and not assessment["plugin_ready"]


def required_instruments(normal):
    import backlog_watch
    with tempfile.TemporaryDirectory() as target:
        root = Path(target)
        folder = root / "bot/receipts/logs"
        folder.mkdir(parents=True)
        raw = b"measurement passed"
        digest = hashlib.sha256(raw).hexdigest()
        (folder / (digest + ".log")).write_bytes(raw)
        records = {k: {"exit": 0, "signal": raw.decode(), "log_sha256": digest}
                   for k in ["read-restore", "wasi-case-table", "proto"]}
        if not normal:
            records.pop("wasi-case-table")
        backlog_watch.ROOT = root
        backlog_watch.verify = lambda: records
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            code = backlog_watch.main(["--verify-only", "--receipts-file", str(root / "result.json")])
        return code == (0 if normal else 1)


if __name__ == "__main__":
    repo, case, mode = sys.argv[1:]

    sys.path.insert(0, str(Path(repo).resolve() / "proto"))
    sys.path.insert(0, str(Path(repo).resolve() / "bot"))
    probe = {"detached-write": detached_write, "stack-line": stack_line, "comment-pages": comment_pages,
             "fuzzy-overlap": lambda normal: fuzzy_overlap(repo, normal),
             "reported-evidence": reported_evidence, "required-instruments": required_instruments}[case]
    passed = probe(mode == "allow")
    print(json.dumps({"case": case, "mode": mode, "passed": passed}, sort_keys=True))
    raise SystemExit(0 if passed else 1)
