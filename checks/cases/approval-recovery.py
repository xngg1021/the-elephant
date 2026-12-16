"""Exercise real approval dispatch twice, without GitHub or an external ledger."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile


def observe(repo, allow):
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(repo / "bot"))
    import backlog_watch as watch
    if Path(watch.__file__).resolve() != repo / "bot/backlog_watch.py":
        raise RuntimeError("unexpected watcher checkout")
    with tempfile.TemporaryDirectory() as tmp:
        watch.ROOT = root = Path(tmp)
        watch.REPORTS_DIR = root / "bot/reports"
        watch.SEARCHES = []
        watch.TRACKED = [11]
        watch.snapshot_issue = lambda n: dict(number=n, state="open", labels=[], comments=0, updated_at="fixture")
        watch.conditional_events = lambda *args, **kwargs: (304, None, [])
        watch._leg_b_enabled = lambda: (True, "offline")
        text = "/approve 11\nfirst"
        expected = [(11, "first")]
        if not allow:
            text += "\n/approve 12\nsecond\n/approve 11\nthird"
            expected += [(12, "second"), (11, "third")]
        comments = [{"id": 88, "body": text, "user": {"login": watch.PRIVATE_REPO.partition("/")[0]}}]
        watch._comments_all = lambda repo, n: comments if n == 1 else []
        delivered = []

        def post(number, body):
            delivered.append((number, body.partition("\n\n<!-- elephant-approval:")[0]))
            return {"id": len(delivered), "url": "offline", "created_at": "fixture"}

        watch.post_upstream_comment = post
        state = root / "bot/state.json"
        state.parent.mkdir()
        for _ in range(2):
            # Recreate a runner with only the persisted receipts and its watch baseline.
            state.write_text(json.dumps({"issue_number": 1, "items": {"11": watch.snapshot_issue(11)},
                                         "watch_numbers": [11], "baseline_at": "2026-12-01"}))
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                code = watch.main(["--state", str(state), "--out", str(root / "bot/outbox"),
                                   "--no-issue", "--approve"])
            if code:
                raise RuntimeError(f"unexpected watcher exit {code}")
        return delivered == expected


if __name__ == "__main__":
    repo, case, mode = sys.argv[1:]
    if case != "approval-recovery" or mode not in ("allow", "deny", "regression"):
        raise SystemExit("expected REPO approval-recovery allow|deny|regression")
    result = observe(Path(repo).resolve(), mode == "allow")
    print(json.dumps({"case": case, "mode": mode, "passed": result}, sort_keys=True))
    raise SystemExit(int(not result))
