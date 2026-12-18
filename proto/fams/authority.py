"""Durable source revocations and the write boundary shared by host adapters."""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3


class RevokedWrite(Exception):
    pass


class Tombstones:
    def __init__(self, path: Path):
        self.path = Path(path)

    @contextmanager
    def transaction(self):
        # All participating processes lock the same database, including while a
        # host is performing its atomic replace. Process death releases the lock.
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(str(self.path) + ".sqlite3", timeout=30, isolation_level=None)
        try:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS derived "
                       "(ref TEXT PRIMARY KEY, parent TEXT NOT NULL, payload TEXT NOT NULL, swept INTEGER NOT NULL)")
            # A swept source may have no derived row. Keep this state in the
            # same transaction as its descendants, separate from attributed events.
            db.execute("CREATE TABLE IF NOT EXISTS swept_sources (ref TEXT PRIMARY KEY NOT NULL)")
            yield db
            db.commit()
        finally:
            db.close()

    def rows(self) -> list[dict]:
        if not self.path.exists():
            return []
        rows = []
        for line in self.path.read_bytes().splitlines():
            try:
                value = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            if isinstance(value, dict) and isinstance(value.get("ref"), str):
                rows.append(value)
        return rows

    def revoke(self, ref: str, reason: str, origin: str) -> dict:
        row = {"ref": ref, "reason": reason, "origin": origin}
        with self.transaction(), self.path.open("a+b") as stream:
            if stream.tell():
                stream.seek(-1, os.SEEK_END)
                if stream.read(1) != b"\n":
                    stream.write(b"\n")
            stream.write((json.dumps(row, sort_keys=True) + "\n").encode())
            stream.flush()
            os.fsync(stream.fileno())
        return row

    def ancestors_in(self, db, ref):
        """All (ref, swept) pairs reachable from ``ref`` through this store's derived table."""
        return db.execute(
            "WITH RECURSIVE ancestors(ref) AS (SELECT ? UNION SELECT d.parent FROM derived d "
            "JOIN ancestors a ON d.ref=a.ref) "
            "SELECT a.ref, COALESCE(d.swept, 0) OR s.ref IS NOT NULL FROM ancestors a "
            "LEFT JOIN derived d ON d.ref=a.ref LEFT JOIN swept_sources s ON s.ref=a.ref", (ref,)
        ).fetchall()

    def revoked_in(self, db, ref):
        return self._revoked(db, ref, None)

    def revoked_with_snapshot(self, db, ref, tombs):
        # Existing overrides own their own policy and may not accept a snapshot.
        if type(self).revoked_in is not Tombstones.revoked_in:
            return self.revoked_in(db, ref)
        return self._revoked(db, ref, tombs)

    def _revoked(self, db, ref, tombs):
        ancestors = self.ancestors_in(db, ref)
        if tombs is None:
            tombs = {row["ref"] for row in self.rows()}
        return any(swept or name in tombs for name, swept in ancestors)

    def is_revoked(self, ref: str) -> bool:
        if not self.store_exists():
            return False
        with self.transaction() as db:
            return self.revoked_in(db, ref)

    def store_exists(self) -> bool:
        return self.path.exists() or Path(str(self.path) + ".sqlite3").exists()

    @contextmanager
    def writable(self, ref: str, version: int):
        # A source starts at authority revision zero. Revocation is terminal.
        with self.transaction() as db:
            if not ref or version != 0 or self.revoked_in(db, ref):
                raise RevokedWrite(f"{ref} has stale or revoked write authority")
            yield

    def assert_writable(self, ref: str) -> None:
        with self.writable(ref, 0):
            pass


def union_revoked(
    pairs: list,
    ref: str,
    *,
    extra_edges: dict | None = None,
    extra_revoked: frozenset = frozenset(),
) -> bool:
    """Fixpoint revocation across every authority store plus in-memory edges.

    ``pairs`` is a list of ``(Tombstones, db | None)``; a ``db`` participates in the
    caller's active transaction, ``None`` opens short read transactions. Single-store
    walks miss cross-store chains (ancestry rows in one store, tombstone in another)
    and authority-free registries, so the fixpoint walks every store and every
    ``extra_edges`` parent link from each newly discovered ancestor. Absent stores
    are skipped without creating files.
    """
    edges = dict(extra_edges or {})
    seen = {ref}
    swept: set[str] = set()
    queue = [ref]
    while queue:
        current = queue.pop()
        candidates: list = []
        parent = edges.get(current)
        if parent is not None:
            candidates.append((parent, 0))
        for auth, db in pairs:
            if not auth.store_exists():
                continue
            if db is not None:
                rows = auth.ancestors_in(db, current)
            else:
                with auth.transaction() as tx:
                    rows = auth.ancestors_in(tx, current)
            candidates.extend(rows)
        for name, sw in candidates:
            if sw:
                swept.add(name)
            if name not in seen:
                seen.add(name)
                queue.append(name)
    tombs: set[str] = set()
    for auth, _ in pairs:
        if auth.store_exists():
            tombs |= {row["ref"] for row in auth.rows()}
    return any(a in tombs or a in swept or a in extra_revoked for a in seen)
