# The Elephant: macOS review and reproducible patches

This branch holds review material, not a deployment. Start with the [independent review of #12 and #14](REVIEW-12-14.md). The [engineering register](ENGINEERING-25.md) tracks the original findings. The [Batch 6 design review](BATCH-6-design-review.md) covers a different set of 25 issues. The [memory study response](DISCUSSION-11-review.md) separates published claims from local controls.

## Verified fork candidate

Use [engine 20346e7](https://github.com/xngg1021/the-elephant/tree/20346e75739cf1509d10ae254817d30cb38f6916) with [ledger 710784d](https://github.com/xngg1021/the-elephant/tree/710784d795707254f3588c906fb6a2b0cc072f7f) for the full integration. The engine already includes the [FAMS port](https://github.com/xngg1021/the-elephant/tree/c44c008badf8fee365d6b7910177bf43850b1812). Do not apply the older patches below on top of it.

All 11 jobs on the fork passed. The [test run](https://github.com/xngg1021/the-elephant/actions/runs/48931550956) ran 333 tests on Ubuntu with Python 3.12. Windows and macOS with Python 3.12 each passed 120 portable tests, as did Ubuntu with Python 3.11, 3.13 and 3.14. No suite skipped tests. A fresh clone on Apple Silicon passed the full 333 tests with Bash 5.3.

The [pin check](https://github.com/xngg1021/the-elephant/actions/runs/48931550909) matched 54 blobs and checkout files. The [receipt run](https://github.com/xngg1021/the-elephant/actions/runs/48931550902) validated 23 revised pairs and ran the measurement-card case offline. I downloaded the receipt and replayed it against a fresh clone. The baseline and withdrawal reproduced the failure. The candidate and measured-zero control passed. This push rehearsed a merge against `1ea30bf`; the upstream PR and scheduled watcher still need their own evidence.

## Replaying the earlier workflow-free patches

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

## Earlier snapshot results and limits

On Apple Silicon with Python 3.12.14 and Bash 5.3, I applied the shared engine patch to a fresh checkout and ran the commands above. All 321 tests passed. The checker matched 48 pinned files. The ledger verifier accepted all 23 pairs in the new edition. The original 10 graph digest failures remain visible. Of 54 changed locators, 46 resolve to files in the source tree. Eight identify the former locator by its hash, not the contents of a missing file.

The full local integration also includes workflow changes and their tests. It passed 330 tests and matched 54 pins. The four-stage rehearsal covered the measurement card only: baseline failed, merged passed, measured zero stayed valid, and reverting the candidate reproduced the failure. This was a local two-parent integration test, not a GitHub PR run.

The workflow changes are not in this package. The watcher verification job still needs its ARK dependency and the post-run sync needs its stale-state check before deployment. The Mac run does not cover native Windows, hosted Linux isolation, or the two scheduled ledger pushes required for #12.
