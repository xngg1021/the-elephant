"""Shared GitHub read boundaries and formatting for the two backlog clients."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re

LOCAL_REPO = os.environ.get("GITHUB_REPOSITORY") or os.environ.get("ELEPHANT_REPOSITORY", "xngg1021/the-elephant")
OWNER = LOCAL_REPO.partition("/")[0]
REQUIRED = ("read-restore", "wasi-case-table", "proto")


def public_text(value):
    # Numeric character references keep the same text in Markdown tables and
    # prose, including literal delimiters and existing entity-looking strings.
    clean = "".join(" " if ord(c) < 32 or ord(c) == 127 else c for c in str(value or ""))
    return "".join(c if c.isalnum() or c in " -.,:/()" else f"&#{ord(c)};" for c in clean)


def comments(run, repo, number):
    result, page = [], 1
    while True:
        response = run(["gh", "api", f"repos/{repo}/issues/{number}/comments?per_page=100&page={page}"])
        rows = json.loads(response.stdout)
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


def validate_instruments(receipts, directory=None):
    for name in REQUIRED:
        r = receipts.get(name, {})
        digest = r.get("log_sha256", "")
        if type(r.get("exit")) is not int or r["exit"] != 0 or not r.get("signal") or not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError(f"required instrument {name} is missing, unsuccessful or has no log")
        if directory is not None:
            data = (directory / "logs" / (digest + ".log")).read_bytes()
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError(f"{name}: instrument log digest mismatch")
            if r["signal"].encode() not in [line.strip() for line in data.splitlines()]:
                raise ValueError(f"{name}: signal absent from instrument log")
