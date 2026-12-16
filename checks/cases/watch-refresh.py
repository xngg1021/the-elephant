"""An event 304 must not freeze a stale watch snapshot indefinitely."""
from contextlib import redirect_stdout
from io import StringIO
import hashlib
import json
import subprocess
from unittest.mock import patch
import os
from pathlib import Path
import sys
import tempfile


def observe(tree, allow):
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(tree / "bot"))
    import backlog_watch as watch
    if Path(watch.__file__).resolve() != tree / "bot/backlog_watch.py":
        raise RuntimeError("wrong watcher under test")
    os.environ.pop("GITHUB_EVENT_NAME", None)
    with tempfile.TemporaryDirectory() as directory, redirect_stdout(StringIO()):
        root = Path(directory).resolve()  # Match the watcher's resolved ROOT on macOS.
        watch.ROOT, watch.REPORTS_DIR = root, root / "reports"
        watch.TRACKED, watch.SEARCHES = [17], []
        item = dict(number=17, title="example", state="open", comments=0,
                    labels=[], updated_at="2026-01-01T00:00:00Z")
        fresh = item if allow else dict(item, state="closed")
        state = root / "state.json"
        watch.save_state(state, dict(items={"17": item}, watch_numbers=[17],
                                     baseline_at="2026-01-01", etag='"same"'))
        watch.conditional_events = lambda etag, *_: (304, etag, [])
        watch.snapshot_issue = lambda n: dict(fresh)
        args = ["--no-issue", "--record", "--state", str(state), "--out", str(root)]
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as record:
            if watch.main(args) != 0:
                raise RuntimeError("watcher failed before observation")
        digest = root / "latest.json"
        changes = json.loads(digest.read_bytes())["changes"] if digest.exists() else []
        expected = [] if allow else [{"type": "state", "number": 17, "from": "open", "to": "closed"}]
        if watch.load_state(state)["items"]["17"] != fresh or changes != expected:
            return False
        if allow and (record.called or digest.exists()):
            return False
        if not allow:
            raw = digest.read_bytes()
            archive = root / f"digest-{hashlib.sha256(raw).hexdigest()}.json"
            digest.write_bytes(b"changed")
            if not archive.is_file() or archive.read_bytes() != raw or record.call_args.args[0][2] != str(archive):
                return False
            # External exports remain readable, but the card must bind a ledger-local file.
            with tempfile.TemporaryDirectory() as external:
                before = state.read_bytes()
                replay = root / "events.json"
                event = {"id": "123", "type": "IssuesEvent", "payload": {"issue": {"number": 17}}}
                replay.write_text(json.dumps([event, event]), encoding="utf-8")
                with patch.object(watch, "conditional_events", return_value=(304, None, [])) as live, \
                     patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as record:
                    if watch.main([*args[:-1], external, "--replay-events", str(replay)]) != 0:
                        return False
                if live.called or state.read_bytes() != before:
                    return False
                raw = (Path(external) / "latest.json").read_bytes()
                if [c.get("event_id") for c in json.loads(raw)["changes"]] != ["123"]:
                    return False
                archive = root / "bot/outbox" / f"digest-{hashlib.sha256(raw).hexdigest()}.json"
                if not archive.is_file() or archive.read_bytes() != raw or record.call_args.args[0][2] != str(archive):
                    return False
        # Check the reporting path on trees that actually supplied the correction.
        if (tree / "bot/watch_reconciliation.py").is_file():
            from watch_reconciliation import reconcile
            row = dict(number=17, url="offline/17", title="example", state=fresh["state"],
                       packet_status="prepared", watch_state=item["state"])
            result = reconcile([row], [])
            if result["totals"]["prepared_closed"] != int(not allow):
                return False
        return True


if __name__ == "__main__":
    repo, case, mode = sys.argv[1:]
    if case != "watch-refresh" or mode not in ("allow", "deny", "regression"):
        raise SystemExit("expected REPO watch-refresh {allow,deny,regression}")
    passed = observe(Path(repo).resolve(), mode == "allow")
    print(json.dumps({"case": case, "mode": mode, "passed": passed}, sort_keys=True))
    raise SystemExit(int(not passed))
