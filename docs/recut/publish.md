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
