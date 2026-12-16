# Offline watch reports

`python -I bot/watch_reconciliation.py --runs runs.json` reports observed run
intervals separately from job log spans and unknown queue times. An optional
per-run `schedule` field from that revision's workflow distinguishes `*/30 * * * *`
from `7,37 * * * *`. Without it the preceding nominal slot stays unknown.
Supply the status
array and comment differences as the two positional arguments for a read-only
packet/watch comparison. Neither mode posts comments or revises packet approvals.
