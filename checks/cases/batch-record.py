"""Exercise the ARK failure boundary before the review issue can be posted."""
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch


def observe(tree, allow):
    sys.path.insert(0, str(tree / "bot"))
    import batch_prep as batch
    if Path(batch.__file__).resolve() != tree / "bot/batch_prep.py":
        raise RuntimeError("wrong batch module")
    with tempfile.TemporaryDirectory() as td, redirect_stdout(StringIO()), redirect_stderr(StringIO()):
        batch.ROOT = root = Path(td)
        batch.STATE_PATH = root / "state.json"
        batch.fetch_issue = lambda n: dict(number=n, state="open", title="sample", labels=[], author="author")
        posts = []

        def remote(cmd, **kw):
            row = {"login": "owner"} if cmd[2] == "user" else []
            if "POST" in cmd:
                # The historical main branch passed fields on argv, development uses stdin.
                fields = (json.loads(kw["input"]) if "input" in kw else
                          dict(v.split("=", 1) for v in cmd if v.startswith(("title=", "body="))))
                if not fields["title"] or not fields["body"]:
                    raise RuntimeError("missing batch fields")
                row = dict(fields, state="open", number=7, user={"login": "owner"},
                           html_url="https://example.invalid/7")
                posts.append(row)
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(row))

        def record(cmd, **kw):
            if Path(cmd[1]).name != "record_digest.py":
                raise RuntimeError("unexpected subprocess")
            if not allow and kw.get("check"):
                raise subprocess.CalledProcessError(1, cmd)
            return subprocess.CompletedProcess(cmd, int(not allow))

        batch._run = remote
        sys.argv = ["batch_prep", "--numbers", "1", "--out", str(root / "batches")]
        with patch.object(subprocess, "run", record):
            result = batch.main()
        return result == int(not allow) and len(posts) == int(allow) and batch.STATE_PATH.exists() == allow


if __name__ == "__main__":
    repo, case, mode = sys.argv[1:]
    if case != "batch-record" or mode not in {"deny", "allow", "regression"}:
        raise SystemExit("invalid probe")
    passed = observe(Path(repo).resolve(), mode == "allow")
    print(json.dumps(dict(case=case, mode=mode, passed=passed), sort_keys=True))
    raise SystemExit(int(not passed))
