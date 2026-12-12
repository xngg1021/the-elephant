# Replaying a proposed change

Follow [the setup guide](foundation.md). Start with the self-contained fixtures:

```bash
python -m pytest -q bot/test_kernel_merge_receipt.py bot/test_kernel_probes.py
```

For a PR, use a full disposable clone and a network-isolated environment as in
`.github/workflows/replay.yml`. Set `BASE`, `HEAD_SHA` and `MERGE` to full
commit IDs. `MERGE` must have exactly those two parents in that order. Set `OUT`
to a fresh directory outside the repository. Review the probe source before
running it. A checkout of a squash commit cannot substitute for the merge preview.

```bash
python -I kernel/merge_receipt.py --repo . --base "$BASE" --candidate "$HEAD_SHA" --merge "$MERGE" --out "$OUT"
python -I kernel/merge_receipt.py --repo . --out "$OUT" --verify
```

For each behavioral case, expect exit codes 1, 0, 0 and 1 on the baseline,
merged change, allowed input and withdrawn change respectively. The verifier
also checks the observations and file hashes. A process crash is not a valid
negative control.

Pair a component JSON file in `checks/cases/` with a Python probe of the same
stem. Declare the primary `source` and any additional paths in `also`. A shared
probe edit selects all its consumers. A missing case or incompatible policy must
stop verification. A documentation-only receipt is not a behavioral proof.
