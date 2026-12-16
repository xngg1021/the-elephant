# Rehearsing watcher recovery

Use the [setup guide](foundation.md) and run the recovery tests against a
throwaway local Git remote. No live issue, approval or scheduled job is needed.

```bash
python -m pytest -q bot/test_mac_recovery.py
python -I checks/full_suite.py
```

The workflow records the restored batch state before staging. An untouched
runner must keep newer ledger edits. If both copies changed differently, or the
baseline is missing and the copies disagree, stop and restore a fresh ledger
before replaying the pending decision. Do not overwrite either side blindly.

An empty index skips the commit, not delivery. The writer must confirm that the
remote tip equals the local HEAD. If an approval was posted but confirmation is
ambiguous, inspect its receipt before retrying. This does not serialize all
independent publishers.

Missing instrument measurements remain warnings. If a log exists, failure to
copy it is an error. A card with no measurement says `not measured`; a real zero
remains `0/40`. The scheduled path handles local packets only.

## Watch reconciliation

The first live poll after upgrade, a UTC date change and an event gap refresh every
saved watch item, including on HTTP 304. One issue is read once per sweep. A batch
candidate alone cannot subscribe an issue to digest notifications. Replays cannot
advance the live checkpoint. A scheduled run in a public GitHub.com repository
checks up to ten schedule records in one public request. An interval over 90
minutes newer than the last sweep triggers reconciliation. This detects a gap
when the next run starts. It cannot start a missed run. Unavailable history
produces a warning and leaves daily and event checks active. A local history
supplied with `--runs PATH` takes precedence. Replays skip the history request.

With `--record`, the watcher archives the exact card input at
`bot/outbox/digest-<digest_sha256>.json`. Verify its SHA-256 after a fresh
ledger checkout. Historical cards without matching bytes remain unverified.
