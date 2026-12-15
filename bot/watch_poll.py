"""Schedule bounded snapshot reconciliation and refresh each issue once."""
import datetime
import http.client
import json
import os
from pathlib import Path
import re


def scheduled_history():
    """Read a bounded public history only inside a scheduled GitHub.com run."""
    if (os.getenv("GITHUB_ACTIONS") != "true" or os.getenv("GITHUB_EVENT_NAME") != "schedule"
            or os.getenv("GITHUB_SERVER_URL") != "https://github.com"):
        return []
    repo = os.environ["GITHUB_REPOSITORY"]
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_bytes())
    target = event["repository"]
    if (target.get("private") is not False or target["full_name"] != repo
            or not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", repo)):
        raise ValueError("public workflow history unavailable")
    # One public read. No credentials, additional permissions or ledger heartbeat.
    api = http.client.HTTPSConnection("api.github.com", timeout=8)
    try:
        api.request("GET", f"/repos/{repo}/actions/workflows/backlog-watch.yml/runs?event=schedule&per_page=10",
                    headers={"User-Agent": "elephant-backlog-watch"})
        response = api.getresponse()
        if response.status != 200:
            raise ValueError("schedule history unavailable")
        recent = json.loads(response.read(1048576))["workflow_runs"]
    finally:
        api.close()
    current, = [r for r in recent if str(r["id"]) == os.environ["GITHUB_RUN_ID"]]
    rows = [r for r in recent if r["event"] == "schedule" and r["name"] == "backlog-watch"
            and r["workflow_id"] == current["workflow_id"] and r["run_number"] <= current["run_number"]]
    if current not in rows or not all(r.get("created_at") for r in rows):
        raise ValueError("incomplete workflow history")
    return rows


def snapshot_due(previous, now: datetime.datetime, runs: Path | None) -> bool:
    """Refresh once a UTC day, or after an observed gap newer than the last sweep."""
    try:
        prior = datetime.datetime.fromisoformat(previous).astimezone(datetime.timezone.utc) if previous else None
    except (TypeError, ValueError, OverflowError):
        prior = None
    overdue = False
    if runs or (os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("GITHUB_EVENT_NAME") == "schedule"):
        if __package__:
            from .watch_timing import run_timing
        else:
            from watch_timing import run_timing
        if runs:
            history = run_timing(json.loads(runs.read_bytes()))
        else:
            try:
                history = run_timing(scheduled_history())
            except (OSError, http.client.HTTPException, ValueError, TypeError, KeyError, AttributeError, OverflowError):
                print("::warning::[schedule] run history unavailable. Daily and event checks remain active.")
                history = []
        for row in history:
            if row["overdue"] and row["event"] == "schedule":
                observed = datetime.datetime.fromisoformat(row[row["interval_basis"]])
                if observed <= now and (prior is None or prior < observed):
                    print(f"::warning::[schedule] {row['interval_seconds']}s between observations "
                          f"at run #{row['run_number']} ({row['interval_basis']})")
                    overdue = True
    return overdue or prior is None or prior > now or prior.date() != now.date()


def refresh(current_items, scope, touched, snapshot_issue, diff, sweep):
    # Fetch once even when an event and a sweep both name a new issue.
    changes = []
    for number in scope:
        if sweep or str(number) not in current_items:
            touched.setdefault(number, [])
    for number, infos in sorted(touched.items()):  # replay must not depend on API ordering across issues either
        infos.sort(key=lambda i: (len(str(i["event_id"])), str(i["event_id"])))  # replay must not depend on API ordering
        key = str(number)
        before = {key: current_items[key]} if key in current_items else {}
        fresh = snapshot_issue(number)
        changes.extend(diff(before, {key: fresh}))
        changes.extend({"type": "activity", "number": number, **info} for info in infos)
        current_items[key] = fresh
    return changes
