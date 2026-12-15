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

## Transition receipts (schema 2)

Use the clean candidate verifier with its matching transition module and pin
reader. A schema 1 receipt must be checked at its historical verifier revision.
The CLI records a protocol per case. The verifier derives it again from Git.

| Protocol | Evidence required |
| --- | --- |
| regression | Real red, green, allowed green and red after restoring the exact base tree |
| introduction | The declared source is absent from the base. Integrated deny and allow fixtures must both pass. No historical failure is claimed. |
| preservation | The batch and summary controls already work on the reviewed development line. Require the checkpoint in history, identical original workflow and probe inputs, and the exact ported probes. Run both before and after, including withdrawal, and require them to stay green. |
| policy-observation | The original blocking-instrument comparison stays negative. The separate summary case must confirm the adopted warning behavior for missing and failing instruments. |

The legacy inventories are recognized by full root tree IDs for upstream main
at `91d3cf5` and fork main at `620096c`. Both require `064eeac` in candidate
history. The old manifest and each old receipt pin must agree with the baseline.
The 27 paths in the transition groups describe work already in that checkpoint.
The additional fork renderer delta has a separate public-page case. The
development checkpoint to candidate comparison always uses normal coverage
rules. The final inventory checks every active pin, including unchanged files.
Retiring a pin while keeping its path in an ordinary change is rejected.

The historical fork renderer eagerly imports Markdown for plain text. Its exact
blob gets an empty Markdown namespace in the text-only comparison. Calling any
Markdown API there fails. Real Markdown rendering is exercised separately with
the installed dependencies. A crash, missing module or malformed JSON can
never stand in for an observed failure.
