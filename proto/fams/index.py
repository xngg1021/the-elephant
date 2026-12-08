"""Failure-origin index with budgeted search (probe, SQLite FTS5)."""
from __future__ import annotations

import re
import sqlite3
import threading

_FTS_TOKEN = re.compile(r"[^\W_]\w*|\d+", re.UNICODE)


def fts5_phrase_query(signature: str) -> str:
    """Plain-text signature -> FTS5 MATCH query of double-quoted phrase literals.

    A raw signature passed to MATCH is parsed as FTS5 query syntax: ':' becomes
    a column filter, '.' a syntax error, '-' / quotes become operators. Each
    token is quoted as a phrase literal (embedded quotes doubled), so the
    search matches what the text says. Returns '' when nothing is matchable.
    """
    tokens = _FTS_TOKEN.findall(signature)
    return " AND ".join('"' + t.replace('"', '""') + '"' for t in tokens)


_TRACE_CONTEXT = re.compile(r"\b(?:[A-Za-z_]*Error|[A-Za-z_]*Exception|Traceback|Errno)\b|\b[\w.]+\.py\b")
_STACK_LINE = re.compile(r"(?i)\bline\s+\d+\b|(?<=\.py):\d+(?=[:\s,]|$)")


def stack_signature(text: str) -> str | None:
    """Only remove diagnostic line locations. Preserve error numbers and file/function identity."""
    return _STACK_LINE.sub("<line>", text) if _TRACE_CONTEXT.search(text) and _STACK_LINE.search(text) else None


class FailureIndex:
    """FTS5 failure index over ONE shared in-memory connection.

    A single :memory: connection with ``check_same_thread=False``, guarded by
    an RLock so every add/search/lookup on the shared connection is
    serialized. Rows written by one worker are visible to every other worker
    (the previous per-thread connections gave each thread its own empty
    database, so a cross-thread lookup returned nothing).
    """

    def __init__(self):
        self._conn = sqlite3.connect(":memory:", check_same_thread=False)
        self._conn.execute("CREATE VIRTUAL TABLE failures USING fts5(signature, fix, owner, ref)")
        self._conn.execute("CREATE TABLE stack_keys(row_id INTEGER PRIMARY KEY, signature TEXT NOT NULL)")
        self._conn.execute("CREATE INDEX stack_key ON stack_keys(signature)")
        self._lock = threading.RLock()

    @property
    def db(self):
        return self._conn

    def add(self, signature: str, fix: str, owner: str, ref: str) -> None:
        with self._lock:
            cursor = self.db.execute("INSERT INTO failures(signature, fix, owner, ref) VALUES (?,?,?,?)", (signature, fix, owner, ref))
            key = stack_signature(signature)
            if key is not None:
                self.db.execute("INSERT INTO stack_keys VALUES (?, ?)", (cursor.lastrowid, key))
            self.db.commit()

    def search(self, query: str, budget: int = 3) -> list[dict]:
        q = fts5_phrase_query(query)
        if not q or budget <= 0:
            return []
        with self._lock:
            rows = self.db.execute(
                "SELECT signature, fix, owner, ref FROM failures WHERE failures MATCH ? LIMIT ?",
                (q, budget),
            ).fetchall()
            key = stack_signature(query)
            if not rows and key is not None:
                rows = self.db.execute(
                    "SELECT f.signature, f.fix, f.owner, f.ref FROM failures f "
                    "JOIN stack_keys k ON k.row_id=f.rowid WHERE k.signature=? ORDER BY f.rowid LIMIT ?",
                    (key, budget),
                ).fetchall()
        return [{"signature": r[0], "fix": r[1], "owner": r[2], "ref": r[3]} for r in rows]

    def lookup(self, signature: str) -> list[dict]:
        with self._lock:
            rows = self.db.execute(
                "SELECT signature, fix, owner, ref FROM failures WHERE signature = ?", (signature,)
            ).fetchall()
        return [{"signature": r[0], "fix": r[1], "owner": r[2], "ref": r[3]} for r in rows]
