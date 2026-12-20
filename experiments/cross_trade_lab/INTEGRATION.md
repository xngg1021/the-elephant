# Full integration on the frozen host

All cases use generated data. The combined job starts with regional exhibition
construction, warehouse staging, a shipment, bilingual print and a spending
limit. It uses the original frozen FAMS and host bytes, plus a new scoped writer.
The [protocol](EXTENSION.md) preceded implementation. No new default requirements.

## Reproduction

Run from the checkout root on Linux x86-64, glibc 2.31+, CPython 3.12 with
libseccomp.so.2 and SQLite FTS5. Use a clean temporary worker. Prepare two
independent seats online. The native suite remains a third seat. The static
OPA binary stays outside Git. Verify it before granting execute permission.

```sh
set -eu
lab=experiments/cross_trade_lab
d=$(mktemp -d)
for seat in expanded sidecar; do
  python3.12 -m venv "$d/$seat"
  "$d/$seat/bin/python" -m pip install --index-url https://pypi.org/simple --only-binary=:all: --require-hashes -r "$lab/$seat.lock"
  "$d/$seat/bin/python" -m pip check
done
curl -fLsS https://github.com/open-policy-agent/opa/releases/download/v1.23.3/opa_linux_amd64_static -o "$d/opa"
printf '%s  %s\n' eb9f15fa31dcef64b0becae753dbd3e27ec6fe7641748614d4ea7903af50bd1c "$d/opa" | sha256sum -c -
chmod 500 "$d/opa"
```

Disconnect the test worker. The full runner also installs the original deny
filter before calling the integration modules or launching child processes.

```sh
"$d/expanded/bin/python" "$lab/full.py" --opa "$d/opa" --audit-python "$d/sidecar/bin/python" --out "$d/results" --max 10
```

Use a fresh destination and `--max 1000` for the extended ladder. For an
extension-only run supply `--extension-only`. The original entry point still
runs the original comparison and prefix ladder. For individual regression tests,
in the same externally network-isolated worker, run:

```sh
for t in boundary flow fair edition transfer scale warehouse building symmetry scenario; do
  "$d/expanded/bin/python" "$lab/${t}_checks.py"
done
for t in policy expo batch; do
  "$d/expanded/bin/python" "$lab/${t}_checks.py" "$d/opa"
done
"$d/sidecar/bin/python" -I "$lab/side_checks.py"
```

## Inputs and boundaries

- The exhibition venue and booth costs are checked by the original fair
  adapters. IFC4 files are reopened and tessellated. The purchaser rounds
  measured volumes up to whole packs, using a separate materials budget.
  Review calculates the same volume directly from rectangular solid parameters.
- SimPy queues three deliveries at one dock. The snapshot includes events
  exactly at hour one. Pint converts the declared staging length. An XML
  Schema requires a positive piece count. A separate check reconciles it
  with the number of unloads. This is a lab format, not an industry message.
  NetworkX prices the path after road closures. Departure follows dock clearance.
  Arrival must precede or coincide with the selected crew start.
- Babel validates a French message, with an additional required-name rule.
  Pillow checks the image and composes the actual print file. A policy process
  consumes both the booth price and material price. The handoff references
  the selected booth, arrival, pieces, itinerary, printed page, pack quantity,
  biography digest and authorized amount. A separate reviewer reopens the
  input files and checks this handoff before the synthetic sink is allowed.
- `trades/integrated/expo` stores 15 revisioned requests and the attempt
  journal. The last revision is returned, checked by a fresh process and
  replayed without a second send. `trades/audit-1` and `trades/audit-15`
  contain independent origin records and time certificates for the actual
  combined events. The proof covers finish versus deadline only.
- `trades/symmetry` contains five variants, two retirement paths and four
  targets. A child process finishes withdrawal inside a controlled barrier.
  Fresh processes retry the same key and issue independent work. In C-all
  the new adapter snapshots the source list for this dispatch and overrides
  the writer's authority hook. It checks every reference inside the original
  SQLite write transaction. The change does not teach the original registry
  to store multiple parents or persist a failure index. A supplied dependency
  list must be complete. The host remains responsible for that list.
- `integrated-scale` is a prefix ladder of cold, isolated jobs. Price, hourly
  rate, durations and defects vary on a deterministic schedule. A separate
  process verifies the closed fixture family using Python standard-library
  parsing and arithmetic. This is not a general IFC, XML or Rego validator.
  The first discrepancy stops the run. One order runs at a time with at most
  two ready activities, one solver worker, 5 seconds per policy process,
  270 seconds checked every ten orders, 300 seconds per child, and 512 MiB
  minimum free disk. Cumulative step time overlaps. VmHWM is for the Python
  worker and excludes separate OPA processes. Per-order binary digest checks
  are included. No throughput claims for production hardware.
