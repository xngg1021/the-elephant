"""An enabled-looking proposal must not substitute for effective main rules."""
import json
from pathlib import Path
import runpy
import sys


def check(root, normal):
    verify = runpy.run_path(str(root / "checks/main_rules.py"))["verify_main_rules"]
    repo, head = "sample/the-elephant", "a" * 40
    branch = {"name": "main", "protected": True,
              "commit": {"sha": head, "url": f"https://api.github.com/repos/{repo}/commits/{head}"}}
    policy = json.loads((root / ".github/main-rules.json").read_bytes())
    detail = dict(policy, id=19, source_type="Repository", source=repo)
    active = [dict(r, ruleset_id=19, ruleset_source=repo, ruleset_source_type="Repository")
              for r in detail["rules"]]
    if normal:
        return verify(repo, branch, active, detail) == {
            "branch": "main", "head": head, "repository": repo, "ruleset_id": 19,
            "checks": ["ledger", "pins", "replay", "test"]}
    for rows, config in (([], detail), (active, dict(detail, enforcement="disabled")),
                         ([r for r in active if r["type"] != "required_status_checks"], detail)):
        try:
            verify(repo, branch, rows, config)
        except ValueError:
            continue
        return False
    return True


if __name__ == "__main__":
    repo, case, mode = sys.argv[1:]
    if case != "main-rules" or mode not in ("regression", "deny", "allow"):
        raise SystemExit("expected REPO main-rules {regression,deny,allow}")
    passed = check(Path(repo).resolve(), mode == "allow")
    print(json.dumps({"case": case, "mode": mode, "passed": passed}, sort_keys=True))
    raise SystemExit(int(not passed))
