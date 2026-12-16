"""Measure actual schedule intervals without inferring dispatch from job logs."""
import datetime as dt


def _utc(value):
    if not value:
        return None
    parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("run timestamps require an explicit UTC offset")
    return parsed.astimezone(dt.timezone.utc)


def _seconds(start, end):
    return round((end - start).total_seconds(), 3) if start and end else None


def run_timing(data):
    """Compare like-for-like timestamps across revisions of backlog-watch.

    An inferred cron slot is just the nearest preceding slot, not a dispatch
    timestamp. Job logs cannot identify queue time or workflow completion.
    """
    raw = data["workflow_runs"] if isinstance(data, dict) else data
    runs = [r for r in raw if r.get("name", "backlog-watch") == "backlog-watch"
            and r.get("event") in (None, "schedule")]
    if len({r["run_number"] for r in runs}) != len(runs) or len({r.get("workflow_id") for r in runs}) > 1:
        raise ValueError("duplicate runs or mixed workflow histories")
    result = []
    previous = {}
    for run in sorted(runs, key=lambda r: r["run_number"]):
        jobs = run.get("jobs", [])
        times = {"created_at": _utc(run.get("created_at")),
                 "run_started_at": _utc(run.get("run_started_at")),
                 "first_job_log": min((_utc(j["log_first_at"]) for j in jobs if j.get("log_first_at")), default=None)}
        end = _utc(run.get("completed_at"))
        last = max((_utc(j["log_last_at"]) for j in jobs if j.get("log_last_at")), default=None)
        created, started = times["created_at"], times["run_started_at"]
        slot = None
        # Runs alone do not contain the workflow cron. Only infer slots from a
        # supplied schedule for that particular revision, even across upgrades.
        minute = {"*/30 * * * *": 0, "0,30 * * * *": 0, "7,37 * * * *": 7}.get(run.get("schedule"))
        if created and run.get("event") == "schedule" and minute is not None:
            slot = created.replace(second=0, microsecond=0) - dt.timedelta(minutes=(created.minute - minute) % 30)
        basis = next((k for k in times if previous.get(k) and times[k]), None)
        interval = _seconds(previous[basis], times[basis]) if basis else None
        row = {"run_number": run["run_number"], "event": run.get("event", "unknown"),
               "conclusion": run.get("conclusion"), "interval_basis": basis,
               "interval_seconds": interval, "nominal_interval_seconds": 1800,
               "overdue": interval is not None and interval > 5400,
               "slot_to_creation_seconds": _seconds(slot, created),
               "creation_to_start_seconds": _seconds(created, started),
               "start_to_completion_seconds": _seconds(started, end),
               "job_log_span_seconds": _seconds(times["first_job_log"], last)}
        for key, value in dict(times, preceding_cron_slot=slot, completed_at=end, last_job_log=last,
                               updated_at=_utc(run.get("updated_at"))).items():
            row[key] = value.isoformat() if value else None
        result.append(row)
        previous = times
    return result
