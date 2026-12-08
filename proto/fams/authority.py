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

    def revoked_in(self, db, ref):
        ancestors = db.execute(
            "WITH RECURSIVE ancestors(ref) AS (SELECT ? UNION SELECT d.parent FROM derived d "
            "JOIN ancestors a ON d.ref=a.ref) SELECT a.ref, COALESCE(d.swept, 0) FROM ancestors a "
            "LEFT JOIN derived d ON d.ref=a.ref", (ref,)
        ).fetchall()
        tombs = {row["ref"] for row in self.rows()}
        return any(swept or name in tombs for name, swept in ancestors)

    def is_revoked(self, ref: str) -> bool:
        with self.transaction() as db:
            return self.revoked_in(db, ref)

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
