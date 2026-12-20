# Optional public-kernel sidecar

Use a third, fresh CPython 3.12 Linux x86-64 environment. Neither package is
loaded by the experiment host. The native ARK integration still permits only
3.1.0 and 3.2.0. Both wheels are distributed under LicenseRef-Source-Lineage-1.0.

Prepare the wheel directory online and run the rest offline. Use a successful
event file with its original request and full outputs, and a fresh directory
outside the checkout. Run the verifier in a separate process.

```sh
python -m pip download --require-hashes --only-binary=:all: -r sidecar.lock -d "$WHEELS"
python -m pip install --no-index --find-links "$WHEELS" --require-hashes -r sidecar.lock
python -m pip check
python -I side_checks.py
python -I sidecar.py "$EVENT" "$AUDIT"
python -I sidecar.py "$EVENT" "$AUDIT" --verify
```

ARK 3.3.0 records the original request, a byte-bound external result and
counterfactual lineage via ResearchStateDB. A second in-memory store tests
same-ID replay and collision. The host supplies all domain results.

Logos 1.0.0 tests whether the deadline can precede the selected installation
finish. Both are integer hours on one explicitly ordered day. Without clock
axioms, the labels h11 and h12 alone admitted a late model even for 11/12.
An inconsistent late hypothesis proves timely completion under these premises.
Changing the deadline to one hour before the recorded finish invalidates the
old proof and yields a late model. No rescheduling occurs. The verifier checks
the original bytes, reopens the ledger read-only and verifies both certificates
against regenerated constraints without a second solver call. No operational
permission follows from this result.
