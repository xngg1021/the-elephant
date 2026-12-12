# the-elephant

A standalone, host-free engine for gated, provenance-backed agent operations —
currently powering a human-gated backlog-triage loop for `NousResearch/hermes-agent`
(issue #54572's wrong-region patch guard as its first converted plugin).

## Layout (three isolated refs)

- **`main`** — the engine: pure-stdlib cores, thin adapters, tests, workflows, scoped byte-pins.
  Code moves only via reviewed PRs + CI gates (`tests`, `pin-check`).
- **`ops-state`** — the unified triage ledger: bot state, digests, batch/decision records,
  site prose and history. The bot's write authority lives here; mutable data never touches `main`.
- **`gh-pages`** — transient CI deploy artifact: the site rendered from `ops-state`
  (0 committed `.html` on `main`).

## Engine inventory

- `proto/fams/` — host-free prototypes: failure-origin index (FTS5), pre-action guard,
  tombstones + derived revocation, concurrency primitives (generation CAS).
- `conversions/54572-fuzzy-guard/` — pure-stdlib core + thin adapter + plugin manifest
  (wrong-region fuzzy-match guard), kernel-processed (CEG/decisions valid).
- `bot/` — the triage loop: `backlog_watch.py` (ETag polling, human-gate digest),
  `batch_prep.py` (packet generation), `record_digest.py` (kernel receipts),
  `gate_post.py` (pre-post 40/8 + kernel gate for hand comments).
- `sh kernel/run.sh` — byte-pin manifest generator; it does not rebuild or delete ledgers.
- `sh kernel/historical.sh NEW_OUTPUT_DIR` — legacy historical reconstruction in a new,
  isolated directory. It uses the legacy local inputs, not an immutable ops-state
  snapshot; its output requires independent verification and can be incomplete.

## Gates

- `tests.yml` — full test suites on pull requests, pushes to `main` and manual runs.
- `pin-check.yml` — `checks/pins/*.sha256` vs Git and checkout bytes on PRs and pushes to `main`.
  Add `-  relative/path` to the owning sheet, run `sh kernel/run.sh` and review the diff.
  Only listed files are refreshed. `python3 checks/pins.py` requires a clean, committed tree.
- Human-gate commands on the batch/watch issues: `/packet <issue> approve|stack|hold`,
  `/approve <issue> [comment]`. Scheduled CI processes only repo-local packets; upstream
  approvals run separately on the rig, with durability limits documented in `bot/README.md`.

## Verify

[Set up the pinned dependencies and run the complete suite](docs/recut/foundation.md).
Each component includes its own guide in `docs/recut/`.

```bash
python -I checks/pins.py
python -I checks/full_suite.py
```
