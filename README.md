# The Elephant: macOS review and reproducible patches

This branch holds review material, not a deployment. Start with the [independent review of #12 and #14](REVIEW-12-14.md). The [engineering register](ENGINEERING-25.md) tracks the original findings. The [Batch 6 design review](BATCH-6-design-review.md) covers a different set of 25 issues. The [memory study response](DISCUSSION-11-review.md) separates published claims from local controls.

## Replaying the code

Use separate clean checkouts of [the upstream repository](https://github.com/c0wb0yp0tat0/the-elephant) at the revisions below. Check `SHA256SUMS` before applying a patch. These patches do not change GitHub workflows.

| Patch | Base commit | Scope |
|---|---|---|
| [engine.patch](engine.patch) | `1ea30bfb7baaa93eb759e6866c1107f3a4c550bd` | 19 files. Host behavior, watcher state, ARK export verification, card probe and new byte pins. |
| [ledger.patch](ledger.patch) | `b34eed2717e17fbf51e87968af1ac65c4b917c0e` | 55 files. Preserves the original observations. Resulting tree `ebbd396eb002dc1c00527b3affff0b86a25f12ab`. |
| [fams.patch](fams.patch) | `91d3cf5603efa70da1ac7f7e0da5203e8a4c3ed6` | Optional alternative for #13 only. Reproduces the tree of the existing upstream port `c44c008`. The engine base already contains that port. |

In each checkout, run `git apply --check /path/to/NAME.patch`, then `git apply --index /path/to/NAME.patch`. Compare `git write-tree` with the expected tree. The engine tree is `e04b699a3c15a9767c3a1022a6cdce057c6f2f6b`. `kernel/check_pins.py` reads `HEAD`, so run it after committing in a disposable test checkout.

For the engine use Python 3.12, Bash 4 or newer and `python -m pip install -r requirements.txt`. Set both environment variables to the pinned checkouts listed in [the replication notes](REVIEW-12-14.md). The ledger checkout needs the original base commit in its Git history.

```sh
python kernel/check_pins.py
python -m pytest proto conversions/54572-fuzzy-guard bot kernel -q -p no:cacheprovider
python kernel/exports.py /path/to/patched-ledger
```

## Results and limits

On Apple Silicon with Python 3.12.14 and Bash 5.3, I applied the shared engine patch to a fresh checkout and ran the commands above. All 321 tests passed. The checker matched 48 pinned files. The ledger verifier accepted all 23 pairs in the new edition. The original 10 graph digest failures remain visible. Of 54 changed locators, 46 resolve to files in the source tree. Eight identify the former locator by its hash, not the contents of a missing file.

The full local integration also includes workflow changes and their tests. It passed 330 tests and matched 54 pins. The four-stage rehearsal covered the measurement card only: baseline failed, merged passed, measured zero stayed valid, and reverting the candidate reproduced the failure. This was a local two-parent integration test, not a GitHub PR run.

The workflow changes are not in this package. The watcher verification job still needs its ARK dependency and the post-run sync needs its stale-state check before deployment. The Mac run does not cover native Windows, hosted Linux isolation, or the two scheduled ledger pushes required for #12.
