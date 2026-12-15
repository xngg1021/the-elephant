# Checking a delivered bundle

This component uses [ARK validation](ark.md). Run the [setup commands](foundation.md)
on this branch before testing. The fixture creates a temporary ledger, publishes
a pair and checks what happens after the delivered bytes change.

```bash
python -m pytest -q bot/test_exports.py
```

For an existing delivery, set `RECEIPTS` to the ledger's `bot/receipts`
directory. Inspect it without posting a comment:

```bash
python -m bot.bundles "$RECEIPTS"
```

A zero exit means the delivered bundle checks passed for this directory.
Historical flat exports need the separate Edition audit. The publisher stages
both exports and both validation reports together. A retry may reuse a matching
directory only when the expected contents agree. If a bundle differs, retain it
for investigation. Do not overwrite it or infer delivery from a card alone.

## Publication measurements

The LP score excludes the delivery marker, whose project name alone can
fire Think Big. The marked result remains in the provenance record.
The LP checker runs again with an empty reply and the same process map. When
the control scores above zero, the reply score is unavailable (`null`). The
measurement keeps the original output and the control separately, since their
counts alone cannot establish how many of the same edges fired.
Posting measures a deterministic marked body, checks for an exact prior
confirmation by the authenticated author, and records the returned URL.
Recovery depends on the prior comment being visible. Publishers in the same
workspace share a SQLite reservation. Independent workspaces have no shared lock.
Ambiguous legacy or incomplete local ledger records require reconciliation.
