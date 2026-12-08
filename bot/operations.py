"""Shared GitHub read boundaries and formatting for the two backlog clients."""
from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import os
import re

LOCAL_REPO = os.environ.get("GITHUB_REPOSITORY") or os.environ.get("ELEPHANT_REPOSITORY", "xngg1021/the-elephant")
OWNER = LOCAL_REPO.partition("/")[0]
REQUIRED = ("read-restore", "wasi-case-table", "proto")


def public_text(value):
    # Numeric character references keep the same text in Markdown tables and
    # prose, including literal delimiters and existing entity-looking strings.
    return re.sub(r"[\\x00-\\x1f\\x7f]", " ", "".join(
        c if c.isalnum() or c in " -.,:/()" else f"&#{ord(c)};"
        for c in str(value or "").replace("\r", " ").replace("\n", " ")
    ))


def comments(run, repo, number):
    result, page = [], 1
    while True:
        response = run(["gh", "api", f"repos/{repo}/issues/{number}/comments?per_page=100&page={page}"])
        rows = json.loads(response.stdout)
        result.extend(rows)
        if len(rows) < 100:
            return result
        page += 1


def search(run, query):
    """GitHub search exposes at most 1,000 rows per query. Partition crowded time ranges."""
    def fetch(q, page):
        cmd = ["gh", "api", "search/issues", "--method", "GET", "-f", f"q={q}",
               "-f", "per_page=100", "-f", f"page={page}", "-f", "sort=created", "-f", "order=asc"]
        result = json.loads(run(cmd).stdout)
        if result.get("incomplete_results"):
            raise RuntimeError(f"GitHub search incomplete at {q!r}, page {page}; keep the previous cursor")
        return result

    def interval(q, start, end):
        first = fetch(q, 1)
        total = first["total_count"]
        if total > 1000:
            if start >= end:
                raise RuntimeError(f"GitHub search truncated at created:{stamp(start)}; keep the previous cursor")
            mid = (start + end) // 2
            return interval(window(start, mid), start, mid) | interval(window(mid + 1, end), mid + 1, end)
        rows = {x["number"] for x in first["items"]}
        for page in range(2, (total + 99) // 100 + 1):
            rows.update(x["number"] for x in fetch(q, page)["items"])
        if len(rows) != total:
            raise RuntimeError(f"GitHub search changed while paging {q!r}; retry before advancing the cursor")
        return rows

    def stamp(t):
        return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    match = re.search(r"\screated:>=(\d{4}-\d{2}-\d{2})\b", query)
    lower = int(dt.datetime.fromisoformat(match[1]).replace(tzinfo=dt.timezone.utc).timestamp()) if match else 0
    prefix = query[:match.start()] + query[match.end():] if match else query

    def window(start, end):
        return f"{prefix} created:{stamp(start)}..{stamp(end)}"

    upper = int(dt.datetime.now(dt.timezone.utc).timestamp())
    return sorted(interval(window(lower, upper), lower, upper))


def validate_instruments(receipts, directory=None):
    for name in REQUIRED:
        r = receipts.get(name, {})
        digest = r.get("log_sha256", "")
        if r.get("exit") != 0 or not r.get("signal") or not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError(f"required instrument {name} is missing, unsuccessful or has no log")
        if directory is not None:
            data = (directory / "logs" / (digest + ".log")).read_bytes()
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError(f"{name}: instrument log digest mismatch")
