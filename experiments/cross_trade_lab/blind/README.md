# Independent handoff exercise

Research only. The operative comparison is between two outputs on the same source bytes.
The host still owns the mapping from a document signal to a revocable dependency.
No experiment grants rights, changes a license, rates a paper, or sends material to a live system.

## What was frozen

See [the protocol](PROTOCOL.md). The sender scans lexical tokens. The receiver parses structure
and separately normalizes words. Both still rely heavily on English patterns, share a coarse
vocabulary and receive the same underlying source. Authors were separated by task, without
access to each other's implementations, original key sets or test corpus. Both outputs were
sealed before the scoring join. The challenge author and the two implementation authors were
separate model workers, not independent human evaluators. The protocol is procedural blinding,
not a secure enclave or an estimate of population reliability.

The 2026-12-21 snapshot includes the [SPDX data](https://github.com/spdx/license-list-data/tree/31ba1a50e5397e00a304dbadc76531740e89ee48)
and [ScanCode LicenseDB](https://github.com/aboutcode-org/scancode-licensedb/tree/5c8c4c5b599bfe84c1b175504ac42602224ca7b1).
Git trees are checked before loading the raw texts. ScanCode contributes its JSON text field,
without category metadata. Three extra JSON entries outside its index are included.
No third-party documents or case keys are redistributed in this branch.

| Source | With text | Fully agreeing outputs | Both outputs empty |
|---|---:|---:|---:|
| SPDX 3.29.0 licenses including deprecated IDs | 740 | 244 | 35 |
| SPDX exceptions | 86 | 70 | 7 |
| ScanCode including non-software and placeholder records | 2,725 | 1,081 | 143 |
| Additional project license files | 31 | 16 | 2 |
| Research snapshots | 18 | 6 | 0 |
| Authored controls | 64 | 52 | 6 |

There were 21 additional ScanCode rows without text. The 3,582 usable license-related
records contain 3,515 distinct byte strings. Aliases and versions are correlated. Catalog
agreement alone is ungraded. In the ScanCode non-commercial category, 30 of 210 rows
lacked that flag on both sides. This is a review queue, not 30 validated errors.

## Positive key and controlled withdrawals

| Panel | Documents | Required | Both found | Sender only | Receiver only | Both missed | Silent documents |
|---|---:|---:|---:|---:|---:|---:|---:|
| Research revisions | 18 | 92 | 81 | 3 | 2 | 6 | 1 |
| Selected SPDX | 40 | 136 | 116 | 11 | 1 | 8 | 2 |
| Project texts | 31 | 117 | 81 | 15 | 2 | 19 | 9 |
| ScanCode spot check | 27 | 26 | 20 | 2 | 1 | 3 | 2 |
| Authored challenges | 64 | 112 | 95 | 2 | 4 | 11 | 9 |

Spot checks take every eighth nonempty non-exception from the sorted non-commercial
category starting with the first. Real keys require selected positives only. Unlisted
signals may be valid. The synthetic closed key gives 45 and 50 exact documents respectively,
42 exact on both sides. The real panel has 41 exact agreements, 14 with a shared miss.
Both missed 36 of 312 required flags and zero of 59 required references. Four of nine
historical pairs had unchanged signatures on both sides despite changed source digests.
Two examples are a change in eligibility for multi-run results and a changed grading rule.

| Arm | Early holds | Completed withdrawals | Writes after withdrawal | Clean writes / 116 |
|---|---:|---:|---:|---:|
| Primary only | 0 | 371 | 371 | 116 |
| Sender list | 0 | 371 | 42 | 116 |
| Full equality | 256 | 115 | 19 | 41 |
| Equality plus independent minimum | 306 | 65 | 0 | 27 |

Each row uses the same 371 individually targeted real-panel trials. The primary comparison
deliberately targets a secondary dependency absent from primary rechecking. Each trial has
its own authority and sink. The last arm uses the key as an outside requirement and measures
an upper bound. If the reviewer also omits the same dependency, the injected loss control
still writes. A real host needs independently maintained requirements and an explicit
response to unreviewed sources. A missing minimum causes review. The lab cannot determine
whether a supplied minimum is itself complete.

The 3,664 per-document Logos questions bind both output fingerprints and the input identity.
The observation alone never entails completeness. A supplied implication changes the result.
An established gap refutes completeness. ARK verifies the external snapshot and decision
binding, with no kernel-executed support. The positive-verdict controls pass integrity checks
even when the outside key witnesses a gap. No positive verdict is used to authorize dispatch.
The lab sink carries only an audit memo marked inconclusive. Each blind intervention treats
one required flag or link as an individually revocable fixture. Actual public sources were
never withdrawn. The supplementary disk replay uses the prior release manifest, including
ledger and receipt dependencies, with a separate process for withdrawal and another for retry.

## Reproduction

Use the existing native environment for the repository suite and the pinned
[sidecar](../sidecar.lock) for the joint run. Run offline after staging source data in a
separate directory. Set LAB to this folder and DATA to the staged input directory.
The review kit contains the frozen keys and source locations. Use new output directories.

```sh
python "$LAB/panel.py" "$DATA" capture
python "$LAB/joint.py" "$DATA" capture joint
python "$LAB/score.py" "$DATA" capture joint
python "$LAB/recheck.py" "$DATA" capture joint disk
```

For a catalog-only replay put GitHub codeload tar archives at the pinned revisions into
DATA as spdx.tgz and scan.tgz. No private keys or review kit are needed for this subset.
Run from this folder in a new scratch output directory.

```sh
python - "$DATA" catalog-run <<'PY'
from pathlib import Path
import sys
from inventory import catalog
from panel import run, write
root, out = map(Path, sys.argv[1:])
out.mkdir()
texts = {m["id"]: dict(kind="license", text=b.decode()) for m, b in catalog(root) if b.strip()}
for role in ("sender", "receiver"):
    write(out / (role + ".json"), run(role, texts))
print(len(texts))
PY
```

The full input directory also contains studies/index.json, licenses/index.json, each
corresponding UTF-8 file named by ID with a .txt suffix, oracle/index.json with authored
challenge text, main-license-key.json, scan-key.json and version-key.json. Required keys use
id, flags and refs. Source indices also carry kind, project, repo, commit, path, date and
sha256. The version key pairs before and after IDs. Recheck the capture against the external
freeze before trusting outputs. Freeze hashes detect differences against a known copy
and do not authenticate a new copy by themselves.
