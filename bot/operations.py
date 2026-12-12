"""Shared GitHub read boundaries for the backlog clients.

`comments` and `search` are adapted from xngg1021's fix/audit-p0-p3 (cbc1619). His repository
constants are deliberately not carried over: the running repository is chosen in backlog_watch.py.
"""
from __future__ import annotations

import datetime as dt
import json
import re


def stage_batch_state(root, dst, *, required=False):
    """Stage the runner's edit, not the potentially stale snapshot it started with."""
    source = root / "bot/batch-state.json"
    if not required and not source.exists():
        return
    target = dst / source.name
    baseline = root / ".batch-state-base"
    local = source.read_bytes()
    if baseline.exists():
        ledger = target.read_bytes() if target.exists() else b"{}\n"
        base = baseline.read_bytes()
        if local == base or local == ledger:
            return
        if ledger != base:
            raise RuntimeError("batch-state.json changed in both the runner and ledger; retry from a fresh restore")
    elif target.exists():
        if local != target.read_bytes():
            raise RuntimeError("missing batch-state baseline for a different ledger; retry from a fresh restore")
        return
    elif required and local == b"{}\n":
        return  # the restore step synthesizes this default for an absent batch
    target.write_bytes(local)


def validate_comment_page(rows, page, seen):
    if not isinstance(rows, list):
        raise RuntimeError(f"comments API returned a non-list payload on page {page}")
    for row in rows:
        comment_id = row.get("id") if isinstance(row, dict) else None
        if not isinstance(comment_id, int) or isinstance(comment_id, bool):
            raise RuntimeError(f"comments API returned an invalid comment ID on page {page}")
        if comment_id in seen:
            raise RuntimeError(f"comments API returned a duplicate comment ID on page {page}")
        seen.add(comment_id)


def comments(run, repo, number):
    """Every comment of an issue; pages until GitHub returns a short page."""
    result, page, seen = [], 1, set()
    while True:
        response = run(["gh", "api", f"repos/{repo}/issues/{number}/comments?per_page=100&page={page}"])
        rows = json.loads(response.stdout)
        validate_comment_page(rows, page, seen)
        result.extend(rows)
        if len(rows) < 100:
            return result
        page += 1


def search(run, query, cursor=None):
    """Resume an interrupted search and partition GitHub's 1,000-result windows."""
    cursor = cursor if cursor is not None else {}
    match = re.search(r"\screated:>=(\d{4}-\d{2}-\d{2})\b", query)
    lower = int(dt.datetime.fromisoformat(match[1]).replace(tzinfo=dt.timezone.utc).timestamp()) if match else 0
    prefix = query[:match.start()] + query[match.end():] if match else query

    def stamp(t):
        return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def window(start, end):
        return {"start": start, "end": end, "page": 1, "read": []}

    if cursor.get("query") != query or cursor.get("complete", True):
        upper = int(dt.datetime.now(dt.timezone.utc).timestamp())
        cursor.clear()
        cursor.update(query=query, through=upper, complete=False, truncated=False,
                      pending=[window(lower, upper)], numbers=[])
    while cursor["pending"]:
        part = cursor["pending"][-1]
        start, end, page = part["start"], part["end"], part["page"]
        q = f"{prefix} created:{stamp(start)}..{stamp(end)}"
        args = ["gh", "api", "search/issues", "--method", "GET", "-f", f"q={q}",
                "-f", "per_page=100", "-f", f"page={page}", "-f", "sort=created", "-f", "order=asc"]
        data = json.loads(run(args).stdout)
        if data.get("incomplete_results"):
            cursor["truncated"] = True
            raise RuntimeError(f"GitHub returned incomplete results for {q!r} page {page}")
        total = data["total_count"]
        if total > 1000:
            if start == end:
                cursor["truncated"] = True
                raise RuntimeError(f"GitHub search exceeded 1,000 rows in one second at {stamp(start)}")
            mid = (start + end) // 2
            cursor["pending"][-1:] = [window(mid + 1, end), window(start, mid)]
            continue
        ids = [item["number"] for item in data["items"]]
        merged = [*part["read"], *ids]
        if (total != part.get("total", total) or len(set(merged)) != len(merged)
                or len(ids) != min(100, max(0, total - (page - 1) * 100))):
            cursor["pending"][-1] = window(start, end)
            cursor["truncated"] = True
            raise RuntimeError(f"GitHub search changed while paging {q!r}; interval must restart")
        if len(merged) < total:
            part.update(read=merged, total=total, page=page + 1)
        else:
            cursor["numbers"].extend(merged)
            cursor["pending"].pop()
    numbers = sorted(set(cursor.pop("numbers")))
    cursor.update(complete=True, truncated=False, result_count=len(numbers))
    return numbers
