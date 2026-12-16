"""The import payload, PR job names and verified snapshots have separate roles."""
import copy
import json
from pathlib import Path
import subprocess
import sys

import pytest
import yaml

from checks.main_rules import CHECKS, verify_main_rules

ROOT = Path(__file__).resolve().parents[1]
POLICY = ROOT / ".github/main-rules.json"
REPO = "sample/the-elephant"


def snapshot():
    head = "a" * 40
    branch = {"name": "main", "protected": True,
              "commit": {"sha": head, "url": f"https://api.github.com/repos/{REPO}/commits/{head}"}}
    detail = dict(json.loads(POLICY.read_bytes()), id=19, source_type="Repository", source=REPO)
    effective = [dict(copy.deepcopy(rule), ruleset_id=19, ruleset_source=REPO,
                      ruleset_source_type="Repository") for rule in detail["rules"]]
    return branch, effective, detail


def test_job_contexts_match_unfiltered_pr_workflows():
    jobs = {}
    for path in (ROOT / ".github/workflows").glob("*.yml"):
        # BaseLoader preserves the literal "on" key across YAML versions.
        workflow = yaml.load(path.read_bytes(), Loader=yaml.BaseLoader)
        events = workflow["on"]
        if "pull_request" not in events:
            continue
        for name, job in workflow["jobs"].items():
            context = job.get("name", name)
            if context in CHECKS:
                assert not events["pull_request"]
                assert context not in jobs
                assert not job.get("strategy", {}).get("matrix")
                jobs[context] = path.name
    assert jobs == {"test": "tests.yml", "pins": "pin-check.yml",
                    "ledger": "edition.yml", "replay": "replay.yml"}
    entries = json.loads(POLICY.read_bytes())["rules"]
    checks = next(r for r in entries if r["type"] == "required_status_checks")
    contexts = checks["parameters"]["required_status_checks"]
    assert {r["context"] for r in contexts} == set(jobs)


def test_verified_snapshot_and_missing_protection():
    branch, effective, detail = snapshot()
    assert verify_main_rules(REPO, branch, effective, detail) == {
        "repository": REPO, "branch": "main", "ruleset_id": 19,
        "head": "a" * 40, "checks": ["ledger", "pins", "replay", "test"]}
    with pytest.raises(ValueError):
        verify_main_rules(REPO, branch, effective, json.loads(POLICY.read_bytes()))
    with pytest.raises(ValueError):
        verify_main_rules(REPO, branch, [], detail)
    with pytest.raises(ValueError):
        verify_main_rules(REPO, dict(branch, protected=False), effective, detail)
    with pytest.raises(ValueError):
        verify_main_rules("other/repo", branch, effective, detail)


@pytest.mark.parametrize("edit", [
    lambda b, e, d: b.update(name="ops-state"),
    lambda b, e, d: d.update(enforcement="disabled"),
    lambda b, e, d: d.update(enforcement="evaluate"),
    lambda b, e, d: d.update(source="other/repo"),
    lambda b, e, d: d.pop("bypass_actors"),
    lambda b, e, d: d.update(bypass_actors=[{"actor_type": "Team"}]),
    lambda b, e, d: d["conditions"]["ref_name"].update(exclude=["refs/heads/main"]),
    lambda b, e, d: e[0].update(ruleset_id=20),
    lambda b, e, d: e[1].update(ruleset_source="other/repo"),
    lambda b, e, d: e.append(e[0]),
    lambda b, e, d: d["rules"].pop(),
])
def test_disabled_partial_or_unrelated_rules_are_not_proof(edit):
    evidence = snapshot()
    edit(*evidence)
    with pytest.raises(ValueError):
        verify_main_rules(REPO, *evidence)


@pytest.mark.parametrize("edit", [
    lambda r, s: r.update(required_approving_review_count=0),
    lambda r, s: r.update(required_approving_review_count=True),
    lambda r, s: r.update(dismiss_stale_reviews_on_push=False),
    lambda r, s: r.update(require_last_push_approval=False),
    lambda r, s: r.update(required_review_thread_resolution=False),
    lambda r, s: s.update(strict_required_status_checks_policy=False),
    lambda r, s: s.update(do_not_enforce_on_create=True),
    lambda r, s: s["required_status_checks"].pop(),
    lambda r, s: s["required_status_checks"][0].update(context="tests"),
    lambda r, s: s["required_status_checks"][0].pop("integration_id"),
    lambda r, s: s["required_status_checks"][0].update(integration_id=1),
])
def test_both_effective_and_configured_rules_must_hold(edit):
    for source in ("configured", "effective"):
        branch, effective, detail = snapshot()
        rows = effective if source == "effective" else detail["rules"]
        params = {row["type"]: row.get("parameters") for row in rows}
        edit(params["pull_request"], params["required_status_checks"])
        with pytest.raises(ValueError):
            verify_main_rules(REPO, branch, effective, detail)


def test_offline_cli_requires_three_readable_snapshots(tmp_path):
    paths = [tmp_path / f"{i}.json" for i in range(3)]
    for path, data in zip(paths, snapshot()):
        path.write_text(json.dumps(data), encoding="utf-8")
    def run():
        return subprocess.run([sys.executable, "-I", str(ROOT / "checks/main_rules.py"),
                               REPO, *paths], cwd=tmp_path, capture_output=True)
    before = [p.read_bytes() for p in paths]
    good = run()
    assert good.returncode == 0 and not good.stderr
    assert json.loads(good.stdout)["verified_snapshot"]["repository"] == REPO
    assert before == [p.read_bytes() for p in paths]
    for payload in (b"[]", b"{", b'{"message":"Not Found"}'):
        paths[1].write_bytes(payload)
        bad = run()
        assert bad.returncode == 1 and not bad.stdout and b"unverified" in bad.stderr
    paths[1].unlink()
    assert run().returncode == 1
