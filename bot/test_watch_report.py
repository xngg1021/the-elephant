"""Read-only snapshot reconciliation and schedule evidence."""
import pytest
from bot.watch_reconciliation import reconcile, run_timing


def test_offline_timing_distinguishes_inferred_slots_queue_and_completion():
    first = {"run_number": 1, "event": "schedule", "schedule": "7,37 * * * *",
             "created_at": "2026-12-15T00:06:00Z",
             "run_started_at": "2026-12-15T00:06:05Z", "completed_at": "2026-12-15T00:07:00Z"}
    second = {"run_number": 2, "event": "schedule", "created_at": "2026-12-15T00:37:00Z",
              "run_started_at": "2026-12-15T00:37:10Z", "updated_at": "2026-12-15T00:38:00Z"}
    a, b = run_timing([second, first])
    assert a["preceding_cron_slot"] == "2026-12-14T23:37:00+00:00"
    assert a["slot_to_creation_seconds"] == 1740 and a["creation_to_start_seconds"] == 5
    assert a["start_to_completion_seconds"] == 55
    assert b["interval_seconds"] == 1860 and b["interval_basis"] == "created_at"
    assert b["start_to_completion_seconds"] is None and not b["overdue"]


def test_job_log_times_never_masquerade_as_workflow_timestamps():
    jobs = [{"log_first_at": "2026-12-15T00:00:00Z", "log_last_at": "2026-12-15T00:01:00Z"}]
    rows = run_timing({"workflow_runs": [{"run_number": 1, "jobs": jobs}, {"run_number": 2,
                       "jobs": [{"log_first_at": "2026-12-15T02:00:00Z"}]}]})
    assert rows[0]["job_log_span_seconds"] == 60 and rows[0]["created_at"] is None
    assert rows[1]["interval_seconds"] == 7200 and rows[1]["interval_basis"] == "first_job_log"
    assert rows[1]["creation_to_start_seconds"] is None and rows[1]["preceding_cron_slot"] is None
    with pytest.raises(ValueError, match="duplicate"):
        run_timing([{"run_number": 1}, {"run_number": 1}])


def test_offline_report_deduplicates_shared_rows_and_separates_cutoff():
    row = dict(number=1, url="url1", title="example", state="closed", merged=True,
               packet_status="prepared", watch_state="open")
    comment = dict(number=1, url="url1", watch_comments=1, comments_at_ledger_time=3, live_comments=4)
    report = reconcile([row, dict(row, number=2, url="url2", watch_state=None)], [comment])
    totals = report["totals"]
    assert totals["unique"] == totals["prepared_closed"] == 2
    assert totals["watched"] == totals["overlap"] == totals["stale_watch_either"] == 1
    assert totals["cutoff_comment_delta"] == 2 and totals["live_comment_delta"] == 3
    assert report["items"][0]["upstream"] == "merged" and row["packet_status"] == "prepared"


def test_offline_report_rejects_duplicate_ids_and_unbound_comments():
    row = dict(number=1, url="url1", title="example", state="open", packet_status=None, watch_state="open")
    with pytest.raises(ValueError, match="duplicate"):
        reconcile([row, row], [])
    with pytest.raises(ValueError, match="unmatched"):
        reconcile([row], [dict(number=1, url="other")])
    with pytest.raises(ValueError, match="missing upstream"):
        reconcile([row], [dict(number=2)])


def test_cron_inference_requires_the_schedule_at_the_observed_revision():
    first = dict(event="schedule", run_number=1, created_at="2026-12-14T14:38:20Z")
    new = dict(first, run_number=2, created_at="2026-12-14T15:38:20Z")
    a, b, c = run_timing([dict(first, schedule="*/30 * * * *"),
                          dict(new, schedule="7,37 * * * *"),
                          dict(new, run_number=3, created_at="2026-12-14T16:38:20Z")])
    assert a["slot_to_creation_seconds"] == 500
    assert b["slot_to_creation_seconds"] == 80
    assert c["preceding_cron_slot"] is None and c["slot_to_creation_seconds"] is None
