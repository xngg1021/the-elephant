# Backlog watch — the human-gated bot

**Purpose:** watch `NousResearch/hermes-agent`'s backlog, run the rig's checks on what changed, and put a receipt-backed digest in front of the human gate. Normal scheduled watching never writes upstream.

## Shape

- **Event/schedule:** GitHub Actions cron (`.github/workflows/backlog-watch.yml`) or a local `no_agent` cron. The watchdog is silent when idle.
- **Read:** authenticated `gh api` against the upstream repo — tracked issues/PRs plus `tool/memory` and `area/compression` searches.
- **Event retention:** all advertised event pages are read. If the retained stream no longer overlaps the previous poll, the digest reports a possible history gap and refreshes in-scope snapshots; individual missing events cannot be reconstructed from snapshots.
- **Diff:** state-file snapshot; only changes print. First run baselines and announces.
- **Verify:** the rig's instruments run on change — read-restore envelope (portable-instrument-kit `RUN.sh`), WASI case table (enforcement-evidence `xcheck.py`), proto battery. Logs land in `bot/receipts/`. In CI all three run from pinned-ref checkouts, and the WASI comparator's runtime-failure regression runs before verification; locally they run from the rig's kit clones (`ELEPHANT_READ_RESTORE_KIT` / `ELEPHANT_ENFORCEMENT_KIT` / `KVNLOO_PLUGIN_CORE` override). CI summarizes instrument results and warns on instrument failures or missing instrument receipts without blocking the watcher; annotations are not guaranteed alerts. If the verification step itself crashes and the receipts file is unreadable, the verify job fails closed on purpose and that run's watch job is skipped — re-run the workflow to recover. Because this policy is warn-not-block, the `required-instruments` comparative probe is intentionally ineligible for `kernel/merge_receipt.py` receipts on this tree — `capture()` fails loudly (`invalid observation`) if its `cases.json` entry is revised, and `bot/test_kernel_merge_receipt.py::test_capture_refuses_policy_divergent_case_loudly` pins that boundary.
- **Kernel:** `record_digest.py` registers the digest as a computation artifact, adds a decision claim, and exports CEG + decision-ledger receipts to `bot/receipts/`.
- **Human gate:** a GitHub issue visible to readers of this repo, assigned to `@c0wb0yp0tat0`, updated only on changes. No Telegram, no extra dashboard.
- **Upstream:** read-only during normal watching; `--approve` can post an explicitly owner-approved comment when run with upstream write credentials.

## Usage

```bash
# baseline (first run), local state, no issue writes
python3 bot/backlog_watch.py --baseline --no-issue --state /tmp/backlog-state.json

# normal local run with rig verification + kernel receipts
python3 bot/backlog_watch.py --verify --record

# dispatch the full seat battery (human-approved only)
python3 bot/backlog_watch.py --dispatch-bench

# execute human-approved commands locally; cron runs only the repo-local packet path
python3 bot/backlog_watch.py --approve
```

## Gate commands

- On the watch issue (this repo, issue #1): `/approve <upstream-issue-number> [comment]` — the
  body after the command is posted upstream only if the command is from the repo owner
  (`c0wb0yp0tat0`). The posting path runs on the rig with upstream-scoped write credentials,
  not in the scheduled workflow. `--approve --durable-ops-state` requires a writable
  `_ops_state` checkout, reads approval receipts from a fetched remote commit, and commits a
  pending receipt before posting; an ambiguous result remains pending for review rather than
  being retried automatically. Approval receipt commits do not synchronize unrelated local
  state, and a dirty ledger checkout or invalid receipt stops the approval path. A definite
  credential denial remains retryable after its denial receipt is persisted. Without the flag,
  the receipt is local only and a lost workspace can permit replay. Concurrent independent
  publishers are not serialized, so neither mode guarantees exactly-once posting.
- On a batch issue (created by `batch_prep.py`, recorded in `bot/batch-state.json`
  `batches`): `/packet <issue> approve|stack|hold` — the decision lands in
  `batch-state.json` `processed` with the deciding comment id, and the batch issue gets a
  confirmation comment. Each confirmation includes a hidden command-identity marker, so a
  retry can recognize it even if the runner died before its receipt was committed.
  Command indexes distinguish multiple decisions in one comment; ambiguous older
  multi-command records stop with an error instead of guessing. Older unmarked
  confirmations cannot be distinguished reliably from a later identical decision.
  `/packet` commands on unrecorded issues are ignored.

## State and outputs

- State: `~/.hermes/state/backlog-watch.json` locally; in CI the authoritative `bot/state.json`, `bot/batch-state.json` and committed receipts are restored from and committed to the `ops-state` branch, with the Actions cache as a state fallback. Interrupted search cursors are persisted there when durable mode is enabled.
- Digest: `bot/outbox/latest.json` + `latest.md`.
- Receipts: `bot/receipts/` (instrument logs, kernel CEG/decision exports, and the verification card — 40/8 composition + kernel verdicts + instrument signals).
- Ledger: `bot/ledger.db` (gitignored; exports are the durable record).

## Verification contract

- First run prints the baseline and creates the human-gate issue (#1).
- Second run is silent.
- A forced state change produces exactly one change report; `--replay-events FILE` replays a saved event list through the same path for deterministic tests.
- Normal scheduled watching does not write upstream; `--approve` is a separate, owner-approved path.

The separate `gate_post.py` publisher measures a snapshot of the comment with
checkers and their map from one resolved ops-state commit, validates the map,
and records input digests. Supply the process map with `--process-map` (or
`ELEPHANT_PROCESS_MAP`) and, if needed, the fetched ref with `--ops-ref`.
Missing or malformed measurements fail; valid partial scores remain partial.
Posting measures a deterministic marked body, checks for an exact prior
confirmation by the authenticated author, and records the returned URL.
Recovery depends on the prior comment being visible. Concurrent publishers
can both observe absence and post; markers do not provide a distributed lock.
Ambiguous legacy or incomplete local ledger records require reconciliation.