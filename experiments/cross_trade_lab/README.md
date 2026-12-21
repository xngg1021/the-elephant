# Cross-trade lab v1

A fork-only experiment on review snapshot `a06f8361812c6881986ca04a00884d9d73b4be1a`.
No production modules, native dependencies, package entry points or workflows change.
Read [the protocol](PROTOCOL.md), [observations](RESULTS.md) and [tool register](SOURCES.md).

## Public claim replay

The [four-case replay](CLAIMS.md) checks pinned evidence, premise changes and
withdrawals across an independently reviewed handoff. It uses only the optional
sidecar environment and leaves the repository license unchanged.

## Full integration

Use [the expanded runbook](INTEGRATION.md) to run all original trades plus
IFC quantities, warehouse, dimensional checks, policy, shipment XML and the
19-step combined job. It also includes the independent secondary-source
withdrawal experiment. The original experiment below remains reproducible
without installing the additional engines.

## Original comparison

Use Linux x86-64, CPython 3.12, libseccomp.so.2, SQLite FTS5, and a clean checkout.
From the repository root, prepare the lab seat with official PyPI wheels only.

```sh
lab=experiments/cross_trade_lab
d=$(mktemp -d)
python3.12 -m venv "$d/lab"
"$d/lab/bin/python" -m pip download --index-url https://pypi.org/simple --require-hashes --only-binary=:all: -r "$lab/lab.lock" -d "$d/wheels"
"$d/lab/bin/python" -m pip install --no-index --find-links "$d/wheels" --require-hashes -r "$lab/lab.lock"
"$d/lab/bin/python" -m pip check
```

Minimal offline run in the activated lab environment, including both transfers and ten real orders:

```sh
python experiments/cross_trade_lab/run.py
```

For persistent evidence in a fresh directory outside the checkout:

```sh
"$d/lab/bin/python" "$lab/run.py" --max 1000 --out "$d/results"
```

The runner denies socket creation, connection, sends and io_uring setup before importing
industry libraries. Children inherit the filter. Use an isolated worker without credentials
or inherited network handles. This is a Linux process filter, not a VM sandbox.
All other commands below assume externally isolated test processes.
For domain unit tests use the lab interpreter on each of
`boundary_checks.py`, `flow_checks.py`, `fair_checks.py`, `scenario_checks.py`,
`edition_checks.py`, `transfer_checks.py` and `scale_checks.py` in this directory.
Do not disable assertions. A successful comparison includes measured failures of weaker arms.

The native seat stays separate. Follow [foundation](../../docs/recut/foundation.md)
for the two pinned external test checkouts and full suite. The exact observed wheels
for the original requirements are recorded in `native.lock`. Agent tests
run against the committed inventory. A worktree with untracked new files is insufficient.
The three stdlib-only replay cases exercise actual dispatch and write counts without lab wheels.
Their related paths are byte-bound, not evidence that the native suite solves the industry tasks.
Use [the sidecar instructions](SIDECAR.md) in a third seat with
`$d/results/C/sequence/fair/1.json` or `3.json`.

## Reading the run

- `runtime.json` records interpreter, distribution versions and the freeze digest.
  `report.json` links each arm to five revisions, control pairs, recovery and memory results.
  Per-arm JSON is saved before checking expectations.
- `C/sequence/fair/1.json` through `5.json` keep the original request, role, step inputs by
  key and hash, results, approval or reason, superseded fields, and sender outcome.
  `attempts.jsonl` preserves prior attempts including returns. Read `sink/*/*.out`
  independently. Each callback uses a fresh filename. An overwrite cannot hide a duplicate.
- Each trial has a fresh private folder. A and B run sequentially, recomputing all
  reachable steps. All four validate products, project role inputs, detect wrong
  versions and reviewers, check known primary retirement, use the same synthetic marker
  scan, and look up confirmed sends. A and B intentionally have no new multi-input
  invalidation or unacknowledged-send reconciliation.
- B and C call the unmodified prototype in `proto/fams`. FailureIndex.add records
  a repair hint in memory. PreActionGuard.check returns allow/warn/block. Warnings
  stay advisory. DerivedRegistry.register binds one summary to one parent.
  Tombstones.revoke records a terminal withdrawal. The write entry is the module
  function `fams.host.write_doc` with a Host instance, a synthetic scanner and an
  observable atomic callback. Each revision has a fresh source ID, authority version 0.
- C and D add input-specific cache reuse, up to two ready tasks, a shared SQLite
  dispatch transaction, additional-source checks, and sink reconciliation. D omits
  FAMS while retaining those additions. The supplementary check covers refs after
  the primary. D loses the last primary check. Another host could implement it.
  New approval and version handling are common host code. The FAMS store has no
  knowledge of booth geometry, solver statuses, publication rules or delivery keys.
- The 284 physical lines in `flow.py` and `boundary.py` include shared controls and
  the native bridge. The host owns the dependency graph, cache integrity, approval
  lifecycle, receipt format, locking and recovery tests. `scenarios.py` is a harness.
  `fair.py`, `edition.py` and `routing.py` own rules and adapters. The independent
  `reference.py` enumerates the tiny integer problem only during evaluation.
- Scope is limited to cooperating local writers, one revision author at a time,
  and two simultaneous delivery attempts. Roles are data projections and fixed role
  checks. They are not security principals. Recovery covers process death around a
  local file replace, not power loss, arbitrary database corruption, independent
  remote queues, or a revision racing another revision. No credentials, user orders
  or network services are needed. Results say nothing about the production triage bot.
