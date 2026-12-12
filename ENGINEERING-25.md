# Engineering review against 1ea30bf and b34eed2

The [25 original findings](https://github.com/c0wb0yp0tat0/the-elephant/issues/3#issuecomment-7509602716) are a different set from the [25 design candidates](BATCH-6-design-review.md). A local witness is limited to its fixture. This review does not authorize production changes.

| Finding | Evidence and remaining boundary |
|---|---|
| P0-01 | The local ledger writer and the manual upstream run passed. The scheduled commit-and-push requirement is still open. |
| P1-01 | `1ea30bf` recovers durable approvals. The recut adds checks for a stale batch snapshot in two sync paths. Live remote failure recovery remains untested. |
| P1-02 | The development branch deduplicates individual commands. The tests replay a cold runner after a missing receipt. |
| P1-03 | `280c30e` has 10 failing graphs in 22 pairs; `b34eed2` has 10 in 23. The separate ARK 3.1.0 edition preserves the source blobs and verifies 23 pairs. |
| P1-04 | The [fork checks](README.md#verified-fork-candidate) passed on `20346e7`. CI checked blobs, working files and the pinned ledger. Linux replayed the measurement case in offline containers. A real PR merge remains untested. |
| P1-05 | Proposed rules specify `pins`, `test`, `merge-receipt`. No live branch policy was applied. The owner decides. |
| P1-06 | Upstream `refs/pull/2/head` still resolves to `d4eec043`. The documentation covers the scope. Object removal is an owner decision. |
| P1-07 | The publisher checks the measurement and the final exported files. A live publication was not attempted. |
| P2-01 | The development branch deliberately warns for unavailable instruments. The comparative probe still rejects a claim of blocking enforcement. A stricter policy needs agreement. |
| P2-02 | Current pin generation is separate from historical reconstruction. The independent edition reproduces the exported graphs, not the whole historical live run. |
| P2-03 | The development branch uses SQLite BEGIN IMMEDIATE. The process-ordering and restart test passed locally. |
| P2-04 | The `c44c008` FAMS port passed with external pins. The detached-write probe passes on the development branch. |
| P2-05 | The #12 check rendered 154 pages. Main has a real deployment. See [the gate review](REVIEW-12-14.md) for the timing issue. |
| P2-06 | The development renderer tests cover the existing title, label and upstream-field fixtures. No live inputs were published. |
| P2-07 | The current ledger map checker reports 40 mechanisms in eight families. Rejection and missing measurements must stay distinct from a measured zero. |
| P2-08 | The issue replay read all 198 comments. The development probe reads 1,027 synthetic rows. Search completeness beyond the provider window remains conditional. |
| P3-01 | The line-drift probe and the FAMS revoke control both passed. |
| P3-02 | The documentation identifies public issue #1 and distinguishes proposed review rules from active settings. |
| P3-03 | The ledger points to available validations. The packet labels historical observations. The card distinguishes a missing measurement from 0/40. |
| P3-04 | The reported-evidence probe rejects an expected-behavior heading as reproduction evidence. A human still owns the design decision. |
| FG-01 | The task workspace wins over a same-name process-directory file. Remote backends are not covered by the local read check. |
| FG-02 | Indentation regression tests cover dedents and mixed prefixes. They do not parse arbitrary replacement syntax. |
| FG-03 | The preflight checks overlap and repeated anchors. No end-to-end latency claim. |
| FG-04 | The pinned local host tests cover BOM and CRLF readback, plus mixed argument shapes. Unsupported update forms stay conservative. |
| FG-05 | The [Windows runner](https://github.com/xngg1021/the-elephant/actions/runs/48931550956/job/150494788158) passed all 120 portable tests, including the pinned host and transport cases. Exact edits now check both LF and CRLF bytes on every OS. |
