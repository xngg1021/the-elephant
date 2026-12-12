# Pull request checks for the ledger and engine

This read-only fork workflow runs on a push to `ci/elephant-risk`. Update its input SHAs together and check the live upstream targets before posting the PRs. It does not run on upstream events or publish anything. The test helpers and dependency versions come from `native/` at the pinned TOOLS commit, not from a moving branch. The old exchange workflow is not invoked.

Run shared checks once on Linux x64: verify license bytes, inspect the diff for personal data, check commit ancestry and documentation, inspect production text I/O, check encoding and whitespace, and replay the two merge receipts offline. These are PR checks, not an audit of all historical objects.

| Host | Failure under test |
| --- | --- |
| Linux x64 3.12 | Full ledger, watcher retry and combined suites; rebuild the historical edition and reject a second build. |
| Windows x64 3.12 | Check Git Bash and byte-exact writes both before and after the guard change. Verify the converted checkout and rebuild. |
| Apple Silicon 3.12 | Check open-reader replacement, case behavior, Unicode paths and dispatch across two workspaces. |
| Linux ARM64 3.11 | Run the portable suite with the oldest interpreter and its native dependency versions. |
| Windows ARM64 3.14 | Verify native interpreter, wheels, Git Bash and task dispatch without x64 emulation. |

Every host checks both ledger checkout modes and runs the combined portable tests. A missing mandatory case, failed install or byte mismatch fails the job. Windows ARM64 3.11 and 3.12 remain blocked for the full dependency set. This profile does not claim release coverage for them.

Merge the ledger into `ops-state`. Merge the watcher into `fix/kaizen-iter29` with a merge commit, then merge the guard. Squashing the watcher drops the parent shared with the guard. If that happens, apply only the guard commit to a fresh branch from the updated development tip and rerun the gate. `SQUASH_DELTA_OK` checks that transplant against the rehearsed squash tree; it does not make a conflicting PR mergeable.
