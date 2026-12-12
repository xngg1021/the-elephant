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
