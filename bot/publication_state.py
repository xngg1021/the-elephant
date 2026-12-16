"""One durable write reservation per event in a single workspace."""
from contextlib import closing
import sqlite3


def record(root, marker, author, body_sha256, remote_id=None):
    """Reserve before POST, or reconcile with a verified remote observation.

    A timeout leaves the reservation pending. Even a confirmed write cannot
    be retried on absence alone. Different checkouts do not share this file.
    """
    path = root / "bot" / "publication.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS writes (marker TEXT PRIMARY KEY, author TEXT NOT NULL, "
                   "body_sha256 TEXT NOT NULL, remote_id TEXT)")
        row = db.execute("SELECT author, body_sha256, remote_id FROM writes WHERE marker=?", (marker,)).fetchone()
        if row is None:
            db.execute("INSERT INTO writes VALUES (?, ?, ?, ?)", (marker, author, body_sha256, remote_id))
        elif remote_id is None:
            raise RuntimeError("publication pending or already confirmed but not visible; refusing to resend")
        elif row[:2] != (author, body_sha256) or row[2] not in (None, remote_id):
            raise RuntimeError("conflicting remote publication identity")
        elif row[2] is None:
            db.execute("UPDATE writes SET remote_id=? WHERE marker=?", (remote_id, marker))
