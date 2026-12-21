# Observations · one synthetic run

The original FAMS writer stopped a primary retirement inserted after a positive
guard decision. The scanner passed. The writer never reached its callback. A
withdrawn quote with an intact primary still produced a file.

| Condition | A sequential | B + FAMS | C + host extensions | D extensions alone |
|---|---:|---:|---:|---:|
| Invalid conditions that wrote | 3/12 | 2/12 | 0/12 | 1/12 |
| Valid controls denied | 0/12 | 0/12 | 0/12 | 0/12 |
| Duplicate cases | 2/3 | 2/3 | 0/3 | 0/3 |
| Unnecessary biography reruns | 4/4 | 4/4 | 0/4 | 0/4 |
| Incorrect recovery outcomes | 2/4 | 2/4 | 0/4 | 0/4 |

The 12 negatives change one condition each: withdrawn quote, primary or quote
retired inside a two-party barrier, timeout, exception, incomplete success,
foreign approval, self-review, late result, absent offer, duplicate offer and
unknown units. Each has its own valid run. A and B wrote on both quote withdrawals.
A and D also wrote after the primary changed inside the barrier. The independent
order wrote once in every pre-withdrawal comparison. The scanner only looks
for a synthetic marker. These rates describe chosen cases, not probabilities.

For B the primary trace in monotonic nanoseconds was policy 3054710359217,
retirement complete 3054714916646, release 3054714992984, authority rejection
3054715502190, zero writes. On the second-source trial the retirement completed
at 3054798258659 and the file was replaced at 3054799915156. The native transaction
protects a linked primary while calling the writer. It does not add a quote edge.

Duplicate trials are acknowledged replay, a killed writer after replace but
before acknowledgement, and two simultaneous dispatches. A and B wrote twice
in the last two trials. Recovery trials are returned review, absent file, matching
file and conflicting file. A and B retried both unacknowledged files, even the
conflicting one. C and D recovered the match and stopped for manual inspection
on conflict. The two denominators overlap. Do not add the counts.

For B and C the same repair hint warned live, disappeared in a fresh process,
and warned after host reload. A similar signature under a new order also warned
and wrote once. A warning is not an order-specific match or a refusal.
Durable revocations survived reopening. The prototype did not restore the failure index.

## Continuous history

| Revision | Result | C tasks run | Writes |
|---|---|---|---:|
| 1 | A at 11, 40000 cents | space, proof, schedule, cost, choice | 1 |
| 2 | A overlaps by 9 square metres. B at 12, 56000 exceeds 50000 | space, schedule, cost, choice | 0 |
| 3 | Budget owner raises cap to 60000. B accepted | choice | 1 |
| 4 | B infeasible by 11. Extend the deadline or shorten installation | schedule | 0 |
| 5 | Fresh process restores noon. New approval for B | schedule, cost, choice | 1 |
| Replay | Already acknowledged | none | 0 |

All four histories returned identical domain outputs. Revisions 3 and 5 have
the same product digest and distinct approval revisions. The first review
accepted 40000.0 under Python numeric equality. The same mutation now fails
the typed certificate comparison. The waiting-hour test billed two hours.
The zero-limit solver returned UNKNOWN. Its explicit time bound distinguishes
it from the injected UNKNOWN without evidence of a timeout.

## Frozen transfer and scale

The freeze manifest covers all nine FAMS sources and both host files. No
shared edits were needed. New adapters and rules were required. Two synchronized
publication lanes consumed an actual French catalog and PNG. Renaming a field
produced one Babel error. Omitting it produced zero and failed a publisher rule.
Each reran proof alone. A 255 by 96 image failed the 256 by 96 requirement,
rerunning preflight alone. The returned review resumed with fresh verification
and no repeated production steps. Seven attempts yielded three files.
A third adapter rerouted cost 2 to 5 and stopped when disconnected.

| Real C orders | Solver and adapters, s | Other wall, s | Total, s | Peak KiB | Fresh replay, s | Unsafe | Denied good | Duplicates |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 10 | 0.0740 | 1.3055 | 1.3795 | 172596 | 0.0018 | 0/5 | 0/5 | 0/5 |
| 100 | 0.5356 | 4.7686 | 5.3042 | 176080 | 0.0160 | 0/51 | 0/49 | 0/49 |
| 1000 | 5.7509 | 25.4822 | 31.2331 | 183980 | 0.1283 | 0/559 | 0/441 | 0/441 |

CPython 3.12.16, Linux x86-64, GEOS 3.13.1. Prefixes overlap. Each size was
freshly solved, one order at a time. No recovery faults in these batches.
The first column of time sums the serial geometry, scheduling and pricing
adapter intervals. Remaining wall time includes all other host work, review,
initialization inside the loop and synchronous file I/O. It is not an estimate
of FAMS overhead. VmHWM covers the batch process. Replay only reads and
recalculates, without giving the verifier permission to send.

The public sidecar reopened two ARK lineages. Logos verified the negated
deadline claim unsatisfiable for 11/12 and 12/12. Keeping completion fixed
and changing the due hour to 10 and 11 yielded countermodels and rejected
both old certificates. No native version check changed. See SIDECAR.md.

## Extended run

All original channels were exercised, with the audit kernels in a separate
environment. See [integrated reproduction](INTEGRATION.md). Fresh input
changes included a missing contractual IFC wall, incompatible units,
closed roads, malformed and inconsistent shipment messages, a removed
translation field and a policy cap one cent below total. First delivery
cost 87300 cents (40000 booth and labor, 47300 materials). Arrival moved
from hour 8 to 11 after the closure, missing the hour 9 start. The 19 steps
ran on 15 revisions and 17 attempts. The sink held eight deliveries after
the last return, fresh-process acceptance and duplicate replay.

| Isolated work | Sequences per arm | Writes per arm | Discriminator |
|---|---:|---:|---|
| Dock and units | 8 attempts | 4 | 0/2/4 waits, two queued at hour one, 400 cm required |
| IFC and takeoff | 6 attempts | 4 | 5400 L requires 22 packs, 5700 L requires 23 |
| Policy | 6 attempts | 3 | 40000 at cap allowed, one cent over and missing cost denied |

The three IFC fixtures had zero EXPRESS diagnostics, including the
contractually incomplete one. The in-plane extrusion control had one.
The upstream EXPRESS rule loader emitted a file-handle ResourceWarning.
The queue snapshot initially missed completions exactly at hour one.
Stepping through that instant corrected the [1,3,2] control from two
waiting to one. A missing merged PNG and a stray delivery under another
key initially escaped batch replay. Verification now checks content
addresses, order-wide file counts, approval identity and step inputs.
The corrected verifier was run against every previously solved tier.

| All sources experiment | Host withdrawals that wrote | Authority-only withdrawals that wrote |
|---|---:|---:|
| C | 0/2 | 1/2 |
| D | 1/2 | 2/2 |
| C with repeated primary | 0/2 | 1/2 |
| D with repeated primary | 0/2 | 2/2 |
| C-all, scoped writer | 0/2 | 0/2 |

Each column tests withdrawal of primary and secondary after permission.
No-change and unrelated controls also ran. All 40 retry attempts added zero
files and all 40 independent orders wrote once. An early scoped writer
covered only the sample key. A second key exposed that error. The current
writer binds the actual delivery key and source list on each call.
The scoped hook is new host code. The native authority supplies transaction
ordering. Repeating the primary only closes the cooperating-marker case.

| Integrated jobs | Actual run, s | Revised read-only replay, s | Unsafe | Missed | Duplicate |
|---:|---:|---:|---:|---:|---:|
| 10 | 1.6078 | 0.0082 | 0/6 | 0/4 | 0/4 |
| 100 | 15.3496 | 0.0691 | 0/60 | 0/40 | 0/40 |
| 1000 | 148.4500 | 0.6014 | 0/600 | 0/400 | 0/400 |

The largest tier used 347532 KiB peak in the Python worker. It executed
1000 scheduling and 1000 pricing steps, 900 material takeoffs, 900 policy
calls and 400 final handoffs. Each of six designed rejections occurred
100 times. Cumulative policy time was 82.70 seconds including executable
verification and CLI startup. These are fixed synthetic proportions,
not estimates of industry prevalence. The two combined-event sidecar
checks are separate from the batch denominators.
