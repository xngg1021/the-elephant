# Main branch rules

[The import file](../../.github/main-rules.json) is a repository ruleset proposal for
GitHub.com. Committing it has no effect on repository settings. An owner can
[import the JSON](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/creating-rulesets-for-a-repository)
after checking that all four jobs run on a PR to the intended branch and that
an independent reviewer is available. Importing on a solo fork can block merges.
The scope is exactly `main`. This leaves the bot's separate `ops-state` writer alone.

| Required GitHub Actions check | PR workflow | Purpose |
| --- | --- | --- |
| `test` | tests.yml | Aggregates all six full-suite jobs |
| `pins` | pin-check.yml | Verifies the checkout and inventory |
| `ledger` | edition.yml | Rebuilds the historical edition and verifies the ledger tip |
| `replay` | replay.yml | Classifies and replays the proposed merge |

Use the actual check names and GitHub Actions app ID 15368 on GitHub.com.
The policy requires an up-to-date branch, an independent review of the last
push, dismissal of stale approvals, resolved threads and no bypass actors.
It blocks deletion and force pushes. It does not enable a merge queue.

## Verify saved evidence offline

Save a fresh set of responses from the same repository using the read-only
[GitHub rules endpoints](https://docs.github.com/en/rest/repos/rules) and
[branch endpoint](https://docs.github.com/en/rest/branches/branches#get-a-branch).
Keep the files outside the checkout and record the capture time with the evidence.

| File | GET path under /repos/OWNER/REPO |
| --- | --- |
| branch.json | `/branches/main` |
| effective.json | `/rules/branches/main?per_page=100` (combine all pages into one array) |
| ruleset.json | `/rulesets/ID` using the repository ruleset ID in effective.json |

Run from the engine root with the actual owner and repository name.

```sh
python -I checks/main_rules.py OWNER/REPO ../branch.json ../effective.json ../ruleset.json
```

The verifier reads only these files. A zero exit means the supplied snapshot
shows the proposed minimum policy on that repository and branch. It cannot
authenticate files, establish their freshness or prove that any PR passed.
An empty effective list, a disabled ruleset, missing evidence or hidden bypass
actors returns nonzero. GitHub can omit bypass actors when the reader lacks
ruleset write access. In that case the owner can review the full response locally.
The verifier checks this specific repository ruleset, not every possible form
of classic branch protection or inherited organization policy.
