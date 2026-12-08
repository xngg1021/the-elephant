# the-elephant

A host-independent Python engine for human-reviewed backlog triage. It tracks selected issues in NousResearch/hermes-agent. The first conversion is the standalone patch guard for issue 54572.

## Repository layout

| Ref | Contents |
| --- | --- |
| `main` | Engine, adapters, tests, workflows and the SHA-256 file manifest. |
| `ops-state` | Durable watch state, command receipts, public batch reports and historical export editions. The fork starts with its own inbox and decisions. |
| `discussion-archive` | The fork owner's contributions to the upstream discussion, with source links. |

GitHub Pages builds an artifact from a specific ledger commit with a specific engine commit. A changed scheduled ledger calls the deployment workflow directly. The fork owner must enable Pages with GitHub Actions as its source for a live deployment.

## Verification

Run from an engine checkout. The test workflow pins the partner plugin and Hermes host at the revisions in `.github/workflows/tests.yml`.

```sh
python -m pip install pytest pyyaml ruamel.yaml Markdown bleach==6.2.0 academic-research-kernel==3.1.0
python -m pytest proto conversions/54572-fuzzy-guard bot -q
sh kernel/run.sh
```

The pin generator only reads the engine. To validate the ledger, fetch the branch, resolve a commit and use a separate worktree.

```sh
git fetch origin refs/heads/ops-state:refs/remotes/origin/ops-state
ledger=$(git rev-parse origin/ops-state)
git worktree add --detach ../elephant-ledger "$ledger"
python kernel/exports.py ../elephant-ledger
python render_site.py --ledger ../elephant-ledger --out ../elephant-site
```

The optional historical replay uses `sh kernel/run.sh --history FULL_OPS_COMMIT OUTPUT_DIR` with a historical commit containing every declared source. The fork archive records the original upstream commit and file digests. The merge evidence in the `merge-receipt-<candidate SHA>` Actions artifact can be replayed with `python kernel/merge_receipt.py --verify --out UNPACKED_ARTIFACT` in a clone containing the base and candidate.

## Review and operations

The intended main-branch rules require an independent approving review after the last push and successful `pins`, `test` and `merge-receipt` checks. The importable ruleset is in `.github/main-rules.json`. Its presence in Git does not activate it. GitHub Settings shows enforcement on the live repository.

The scheduled watcher reads upstream and posts to this fork's public issues. It processes repo-local `/packet` decisions. A separate manually operated command can publish a specifically approved upstream comment. See [the bot documentation](bot/README.md).
