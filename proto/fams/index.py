"""Failure-origin index with budgeted search (probe, SQLite FTS5)."""
from __future__ import annotations

import hashlib
import re
import sqlite3
import threading

_FTS_TOKEN = re.compile(r"[^\W_]\w*|\d+", re.UNICODE)
_SHA40 = re.compile(r"\b[0-9a-fA-F]{40}\b")
_WS = re.compile(r"\s+")


def fts5_phrase_query(signature: str) -> str:
    """Plain-text signature -> FTS5 MATCH query of double-quoted phrase literals."""
    if not isinstance(signature, str):
        raise TypeError("signature must be a str")
    tokens = _FTS_TOKEN.findall(signature)
    return " AND ".join('"' + t.replace('"', '""') + '"' for t in tokens)


_TRACE_CONTEXT = re.compile(r"\b(?:[A-Za-z_]*Error|[A-Za-z_]*Exception|Traceback|Errno)\b|\b[\w.]+\.py\b")
_STACK_LINE = re.compile(r"(?i)(?P<prefix>,\s*|\bat\s+)line\s+\d+\b|(?<=\.py):\d+(?=[:\s,]|$)")


def stack_signature(text: str) -> str | None:
    """Only remove diagnostic line locations. Preserve error numbers and file/function identity."""
    if not _TRACE_CONTEXT.search(text):
        return None
    key, locations = _STACK_LINE.subn(r"\g<prefix><line>", text)
    return key if locations else None


def normalized_payload_signature(text: str) -> str:
    """Fallback signature when no stack trace is present: normalize 40-hex SHAs and whitespace."""
    if not isinstance(text, str):
        raise TypeError("text must be a str")
    norm = _SHA40.sub("<sha>", text)
    norm = _WS.sub(" ", norm).strip()
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def dedup_signature(payload: str) -> str:
    """Composed dedup key: stack_signature when trace context exists, normalized payload otherwise."""
    if not isinstance(payload, str):
        raise TypeError("payload must be a str")
    sig = stack_signature(payload)
    if sig is not None:
        return "stack:" + hashlib.sha256(sig.encode("utf-8")).hexdigest()
    return "norm:" + normalized_payload_signature(payload)


class FailureIndex:
    """FTS5 failure index over ONE shared in-memory connection."""

    def __init__(self):
        self._conn = sqlite3.connect(":memory:", check_same_thread=False)
        self._conn.execute("CREATE VIRTUAL TABLE failures USING fts5(signature, fix, owner, ref)")
        self._conn.execute("CREATE TABLE stack_keys(row_id INTEGER PRIMARY KEY, signature TEXT NOT NULL)")
        self._conn.execute("CREATE INDEX stack_key ON stack_keys(signature)")
        self._conn.execute("CREATE TABLE dedup_keys(row_id INTEGER PRIMARY KEY, dkey TEXT NOT NULL)")
        self._conn.execute("CREATE INDEX dedup_key ON dedup_keys(dkey)")
        self._lock = threading.RLock()

    @property
    def db(self):
        return self._conn

    def add(self, signature: str, fix: str, owner: str, ref: str) -> None:
        for field_name, value in (("signature", signature), ("fix", fix), ("owner", owner), ("ref", ref)):
            if not isinstance(value, str):
                raise TypeError(f"{field_name} must be a str")
        with self._lock:
            try:
                cursor = self.db.execute(
                    "INSERT INTO failures(signature, fix, owner, ref) VALUES (?,?,?,?)",
                    (signature, fix, owner, ref),
                )
                key = stack_signature(signature)
                if key is not None:
                    self.db.execute("INSERT INTO stack_keys VALUES (?, ?)", (cursor.lastrowid, key))
                self.db.execute("INSERT INTO dedup_keys VALUES (?, ?)", (cursor.lastrowid, dedup_signature(signature)))
                self.db.commit()
            except BaseException:
                if self.db.in_transaction:
                    self.db.rollback()
                raise

    def add_if_unique(self, signature: str, fix: str, owner: str, ref: str) -> dict | None:
        """Atomically insert unless a row with the same dedup_signature already exists."""
        for field_name, value in (("signature", signature), ("fix", fix), ("owner", owner), ("ref", ref)):
            if not isinstance(value, str):
                raise TypeError(f"{field_name} must be a str")
        dkey = dedup_signature(signature)
        with self._lock:
            existing = self.db.execute(
                "SELECT f.signature, f.fix, f.owner, f.ref FROM failures f "
                "JOIN dedup_keys d ON d.row_id=f.rowid WHERE d.dkey=? ORDER BY f.rowid LIMIT 1",
                (dkey,),
            ).fetchone()
            if existing is not None:
                return {"signature": existing[0], "fix": existing[1], "owner": existing[2], "ref": existing[3]}
            try:
                cursor = self.db.execute(
                    "INSERT INTO failures(signature, fix, owner, ref) VALUES (?,?,?,?)",
                    (signature, fix, owner, ref),
                )
                key = stack_signature(signature)
                if key is not None:
                    self.db.execute("INSERT INTO stack_keys VALUES (?, ?)", (cursor.lastrowid, key))
                self.db.execute("INSERT INTO dedup_keys VALUES (?, ?)", (cursor.lastrowid, dkey))
                self.db.commit()
            except BaseException:
                if self.db.in_transaction:
                    self.db.rollback()
                raise
        return None

    def _fetch_filtered(self, sql: str, params: tuple, budget: int, is_excluded) -> list[dict]:
        """Fetch bounded pages under self._lock and apply is_excluded outside the lock."""
        page_size = max(budget * 4, 32)
        offset = 0
        results: list[dict] = []
        while len(results) < budget:
            with self._lock:
                rows = self.db.execute(f"{sql} LIMIT ? OFFSET ?", (*params, page_size, offset)).fetchall()
            if not rows:
                break
            for r in rows:
                rec = {"signature": r[0], "fix": r[1], "owner": r[2], "ref": r[3]}
                if not is_excluded(rec):
                    results.append(rec)
                    if len(results) >= budget:
                        return results
            if len(rows) < page_size:
                break
            offset += len(rows)
        return results

    def search(self, query: str, budget: int = 3, *, is_excluded=None) -> list[dict]:
        if not isinstance(query, str):
            raise TypeError("query must be a str")
        if isinstance(budget, bool) or not isinstance(budget, int) or budget <= 0:
            return []
        q = fts5_phrase_query(query)
        if not q or budget <= 0:
            return []
        if is_excluded is None:
            with self._lock:
                rows = self.db.execute(
                    "SELECT signature, fix, owner, ref FROM failures WHERE failures MATCH ? ORDER BY rowid LIMIT ?",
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

        results = self._fetch_filtered(
            "SELECT signature, fix, owner, ref FROM failures WHERE failures MATCH ? ORDER BY rowid",
            (q,),
            budget,
            is_excluded,
        )
        if not results:
            key = stack_signature(query)
            if key is not None:
                results = self._fetch_filtered(
                    "SELECT f.signature, f.fix, f.owner, f.ref FROM failures f "
                    "JOIN stack_keys k ON k.row_id=f.rowid WHERE k.signature=? ORDER BY f.rowid",
                    (key,),
                    budget,
                    is_excluded,
                )
        return results

    def lookup(self, signature: str) -> list[dict]:
        if not isinstance(signature, str):
            raise TypeError("signature must be a str")
        with self._lock:
            rows = self.db.execute(
                "SELECT signature, fix, owner, ref FROM failures WHERE signature = ? ORDER BY rowid",
                (signature,),
            ).fetchall()
        return [{"signature": r[0], "fix": r[1], "owner": r[2], "ref": r[3]} for r in rows]

    def lookup_stack_key(self, signature: str, budget: int = 3, *, is_excluded=None) -> list[dict]:
        if not isinstance(signature, str):
            raise TypeError("signature must be a str")
        if isinstance(budget, bool) or not isinstance(budget, int) or budget <= 0:
            return []
        key = stack_signature(signature)
        if key is None:
            return []
        if is_excluded is None:
            with self._lock:
                rows = self.db.execute(
                    "SELECT f.signature, f.fix, f.owner, f.ref FROM failures f "
                    "JOIN stack_keys k ON k.row_id=f.rowid WHERE k.signature=? ORDER BY f.rowid LIMIT ?",
                    (key, budget),
                ).fetchall()
            return [{"signature": r[0], "fix": r[1], "owner": r[2], "ref": r[3]} for r in rows]
        return self._fetch_filtered(
            "SELECT f.signature, f.fix, f.owner, f.ref FROM failures f "
            "JOIN stack_keys k ON k.row_id=f.rowid WHERE k.signature=? ORDER BY f.rowid",
            (key,),
            budget,
            is_excluded,
        )

    def lookup_dedup_key(self, dkey: str, budget: int = 3, *, is_excluded=None) -> list[dict]:
        if not isinstance(dkey, str):
            raise TypeError("dkey must be a str")
        if isinstance(budget, bool) or not isinstance(budget, int) or budget <= 0:
            return []
        if is_excluded is None:
            with self._lock:
                rows = self.db.execute(
                    "SELECT f.signature, f.fix, f.owner, f.ref FROM failures f "
                    "JOIN dedup_keys d ON d.row_id=f.rowid WHERE d.dkey=? ORDER BY f.rowid LIMIT ?",
                    (dkey, budget),
                ).fetchall()
            return [{"signature": r[0], "fix": r[1], "owner": r[2], "ref": r[3]} for r in rows]
        return self._fetch_filtered(
            "SELECT f.signature, f.fix, f.owner, f.ref FROM failures f "
            "JOIN dedup_keys d ON d.row_id=f.rowid WHERE d.dkey=? ORDER BY f.rowid",
            (dkey,),
            budget,
            is_excluded,
        )
