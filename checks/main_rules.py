"""Verify saved GitHub.com main-branch evidence offline. No network or writes."""
import argparse
import json
from pathlib import Path
import re
import sys

CHECKS = frozenset({"test", "pins", "ledger", "replay"})
ACTIONS = 15368
REQUIRED = {"deletion", "non_fast_forward", "pull_request", "required_status_checks"}


def _require(condition, reason):
    if not condition:
        raise ValueError(reason)


def _rows(value, label):
    _require(isinstance(value, list) and all(isinstance(r, dict) for r in value),
             f"{label}: expected an array of objects")
    return value


def _validate_rules(rows, label):
    rules = {}
    for row in _rows(rows, label):
        kind = row.get("type")
        _require(isinstance(kind, str), f"{label}: invalid rule type")
        if kind in REQUIRED:
            _require(kind not in rules, f"{label}: duplicate {kind} rule")
            rules[kind] = row.get("parameters", {})
            _require(isinstance(rules[kind], dict), f"{label}: invalid {kind} parameters")
    missing = sorted(REQUIRED - rules.keys())
    _require(not missing, f"{label}: missing rules {missing}")
    review = rules["pull_request"]
    approvals = review.get("required_approving_review_count")
    _require(type(approvals) is int and approvals >= 1, f"{label}: approval required")
    for field in ("dismiss_stale_reviews_on_push", "require_last_push_approval",
                  "required_review_thread_resolution"):
        _require(review.get(field) is True, f"{label}: {field} must be true")
    status = rules["required_status_checks"]
    _require(status.get("strict_required_status_checks_policy") is True,
             f"{label}: strict checks required")
    _require(status.get("do_not_enforce_on_create", False) is False,
             f"{label}: checks must apply on creation")
    checks = _rows(status.get("required_status_checks"), label)
    for context in sorted(CHECKS):
        matches = [c for c in checks if c.get("context") == context]
        _require(len(matches) == 1 and type(matches[0].get("integration_id")) is int
                 and matches[0]["integration_id"] == ACTIONS,
                 f"{label}: expected one GitHub Actions check named {context}")


def verify_main_rules(repository, branch, effective, ruleset):
    """Read /branches/main, /rules/branches/main and /rulesets/{id} responses, in order.

    The branch commit URL, ruleset source and effective rule provenance must
    identify the same repository. An import template alone is never evidence.
    """
    _require(isinstance(repository, str) and re.fullmatch(r"[\w.-]+/[\w.-]+", repository),
             "expected OWNER/REPO")
    _require(isinstance(branch, dict) and branch.get("name") == "main"
             and branch.get("protected") is True, "main is not proven protected")
    commit = branch.get("commit")
    _require(isinstance(commit, dict) and isinstance(commit.get("sha"), str)
             and re.fullmatch("[0-9a-f]{40}", commit["sha"]), "missing main commit")
    head = commit["sha"]
    url = f"https://api.github.com/repos/{repository}/commits/{head}"
    _require(str(commit.get("url")).casefold() == url.casefold(), "branch source mismatch")
    _require(isinstance(ruleset, dict) and ruleset.get("enforcement") == "active"
             and ruleset.get("target") == "branch", "active branch ruleset required")
    rid = ruleset.get("id")
    _require(type(rid) is int and rid > 0 and ruleset.get("source_type") == "Repository"
             and str(ruleset.get("source")).casefold() == repository.casefold(),
             "expected repository ruleset ID and source")
    _require(ruleset.get("bypass_actors") == [], "bypass actors present or undisclosed")
    conditions = ruleset.get("conditions")
    _require(isinstance(conditions, dict) and conditions.get("ref_name") ==
             {"include": ["refs/heads/main"], "exclude": []}, "expected exact main ref")
    _validate_rules(ruleset.get("rules"), "ruleset")
    selected = []
    for row in _rows(effective, "effective rules"):
        if row.get("ruleset_id") == rid:
            _require(type(row["ruleset_id"]) is int and row.get("ruleset_source_type") == "Repository"
                     and str(row.get("ruleset_source")).casefold() == repository.casefold(),
                     "effective ruleset source mismatch")
            selected.append(row)
    _validate_rules(selected, "effective rules on main")
    return dict(repository=repository, branch="main", ruleset_id=rid, head=head,
                checks=sorted(CHECKS))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository", metavar="OWNER/REPO")
    for name in ("branch", "effective", "ruleset"):
        parser.add_argument(name, type=Path, metavar=name.upper() + ".json")
    args = parser.parse_args(argv)
    try:
        snapshots = [json.loads(p.read_bytes()) for p in (args.branch, args.effective, args.ruleset)]
        result = verify_main_rules(args.repository, *snapshots)
    except (OSError, ValueError) as exc:
        print(f"main rules unverified: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({"verified_snapshot": result}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
