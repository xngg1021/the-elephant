# Public backlog review

The scheduled job reads selected issues, pull requests and comments from NousResearch/hermes-agent. This fork's watch and batch issues are public. People can see the referenced thread, author, title, labels, selected comment excerpt, proposed action, account voting, and verification summary. Receipts in the public ledger include the corresponding digests and instrument logs.

## Commands

| Entry point | Effect |
| --- | --- |
| `python bot/backlog_watch.py --baseline --no-issue --state /tmp/watch.json` | Build a local snapshot. |
| `python bot/backlog_watch.py --verify-only --receipts-file /tmp/verify.json` | Run the read/restore, WASI and prototype instruments. A missing instrument, failing exit or missing bound log fails verification. |
| `python bot/backlog_watch.py --state bot/state.json --receipts-file /tmp/verify.json --record --packets` | Scheduled command. Record the digest and process the repository owner's packet decisions on known batch issues. |
| `python bot/batch_prep.py --numbers 54572 --no-issue` | Prepare a batch locally and record its evidence. |
| `python bot/backlog_watch.py --approve` | Manual upstream posting path using an explicitly enabled operator credential and an owner-issued approval in the watch inbox. |
| `python bot/gate_post.py draft.md --repo OWNER/REPO --issue NUMBER` | Measure a draft using one fixed ops revision. An explicit `--post` records the measured publication and its returned GitHub permalink. |

Set `ELEPHANT_REPOSITORY=owner/repo` outside Actions to select a different fork. The owner is derived from that repository. The watch creates or rediscovers its inbox. New forks can already have PR #1, so the inbox number is read from the ledger.

## State and verification

The job restores `bot/state.json`, `bot/batch-state.json`, and `bot/receipts/` from the same ops-state checkout. After a change it commits updated state, logs, exports and reports to the ledger. Each packet confirmation binds the batch, source comment, command position and target. A fresh runner reconciles already posted confirmations from the owner or configured publisher. The scheduled job runs with `LEG_B=0`.

Issue search partitions large time ranges. Snapshots report both the number of comments GitHub advertises and the number read. A gap in the event feed triggers a snapshot refresh and leaves a coverage note. A reported reproduction section, an executed reproduction and a delivered release have separate counts. A verified delivery needs the bound reproduction receipt, release tag and matching bytes.

The three instruments use the pinned checkouts in the watch workflow. Locally, point `ELEPHANT_READ_RESTORE_KIT`, `ELEPHANT_ENFORCEMENT_KIT` and `KVNLOO_PLUGIN_CORE` at those checkouts. Raw bytes live under `bot/receipts/logs/<sha256>.log` and run summaries under `bot/receipts/runs/`. The ARK check validates each final exported CEG and decision-ledger file. Dry-run publication measurements use temporary storage.
