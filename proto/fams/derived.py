"""Derived-artifact revocation registry (probe).

When an authoritative source is tombstoned, every artifact derived from it
(summary, embedding, profile) becomes stale and must be flagged revoked --
while the rows themselves remain readable. Revocation here is a flag, not a
deletion: reads still return the rows, they just carry ``revoked=True``.
"""
from __future__ import annotations

import json
from .authority import RevokedWrite

KINDS = frozenset({"summary", "embedding", "profile"})


def _check_migration(db, row):
    ref = row["ref"]
    existing = db.execute("SELECT parent, payload FROM derived WHERE ref=?", (ref,)).fetchone()
    if existing is None:
        return
    parent, payload = existing
    if parent != row["source_ref"]:
        raise ValueError(f"conflicting derived parentage for {ref!r}: "
                         f"durable {parent!r} vs in-memory {row['source_ref']!r}")
    # Only revocation is cumulative. Compare JSON types too (true != 1).
    stored = dict(json.loads(payload), revoked=False)
    if json.dumps(stored, sort_keys=True) != json.dumps(dict(row, revoked=False), sort_keys=True):
        raise ValueError(f"conflicting derived payload for {ref!r}")


class DerivedRegistry:
    def __init__(self, tombstones=None):
        self._rows = []
        self._revoked = set()
        self.authority = tombstones

    def register(self, ref, kind, source_ref, **metadata):
        """Register one derived artifact tied to ``source_ref``."""
        if kind not in KINDS:
            raise ValueError(f"unknown derived kind {kind!r}; expected one of {sorted(KINDS)}")
        if {"ref", "source_ref", "kind", "revoked"} & metadata.keys():
            raise ValueError("reserved derived metadata")
        if self.authority is not None:
            row = dict(metadata, ref=ref, source_ref=source_ref, kind=kind, revoked=False)
            with self.authority.transaction() as db:
                if db.execute("SELECT 1 FROM derived WHERE ref=?", (ref,)).fetchone():
                    raise ValueError(f"derived ref {ref!r} is already registered")
                if self.authority.revoked_in(db, source_ref):
                    raise RevokedWrite(f"source {source_ref!r} is revoked")
                db.execute("INSERT INTO derived VALUES (?,?,?,0)", (ref, source_ref, json.dumps(row)))
            return row
        if any(r["ref"] == ref for r in self._rows):
            raise ValueError(f"derived ref {ref!r} is already registered")
        if source_ref in self._revoked or any(r["ref"] == source_ref and r["revoked"] for r in self._rows):
            raise RevokedWrite(f"source {source_ref!r} is revoked")
        row = {"ref": ref, "kind": kind, "source_ref": source_ref, "revoked": False}
        row.update(metadata)
        self._rows.append(row)
        return dict(row)

    def sweep(self, source_ref):
        """Flag every derived row for ``source_ref`` revoked, transitively; return the count.

        A derived artifact can itself be a source for further artifacts, so the
        sweep walks the whole downstream closure (BFS over ``source_ref``
        chains), not just direct children. Idempotent: a second sweep returns
        the same count and deletes nothing.
        """
        if self.authority is not None:
            with self.authority.transaction() as db:
                descendants = db.execute(
                    "WITH RECURSIVE ds(ref) AS (SELECT ref FROM derived WHERE parent=? UNION "
                    "SELECT d.ref FROM derived d JOIN ds ON d.parent=ds.ref) SELECT ref FROM ds",
                    (source_ref,),
                ).fetchall()
                db.executemany("UPDATE derived SET swept=1 WHERE ref=?", descendants)
                return len(descendants)
        self._revoked.add(source_ref)
        seen = set()
        queue = [source_ref]
        while queue:
            current = queue.pop(0)
            for r in self._rows:
                if r["source_ref"] == current and r["ref"] not in seen:
                    seen.add(r["ref"])
                    self._revoked.add(r["ref"])
                    r["revoked"] = True
                    queue.append(r["ref"])
        return len(seen)

    def revoke_with(self, tombstones, source_ref, reason, origin):
        """Tombstone the authoritative source and cascade-revoke its downstream closure.

        ``tombstones`` is a ``Tombstones`` instance; the source row is appended
        there (writes refused for it afterwards) and every derived artifact in
        the transitive closure is flagged revoked here.
        """
        if self.authority is None:
            # Check all rows before appending any prior revocations.
            with tombstones.transaction() as db:
                for row in self._rows:
                    _check_migration(db, row)
            migrated_swept = {row["ref"] for row in self._rows if row["revoked"] or row["ref"] in self._revoked}
            prior_revoked = sorted(ref for ref in self._revoked if ref not in migrated_swept and ref != source_ref)
            for ref in prior_revoked:
                tombstones.revoke(ref, reason, origin)
            with tombstones.transaction() as db:
                for row in self._rows:
                    # Another writer may have registered the ref since preflight.
                    _check_migration(db, row)
                    swept = int(row["revoked"] or row["ref"] in self._revoked)
                    db.execute(
                        "INSERT INTO derived VALUES (?,?,?,?) "
                        "ON CONFLICT(ref) DO UPDATE SET swept = MAX(swept, excluded.swept)",
                        (row["ref"], row["source_ref"], json.dumps(row), swept),
                    )
            self.authority = tombstones
            self._rows.clear()
            self._revoked.clear()
        if self.authority.path.resolve() != tombstones.path.resolve():
            raise ValueError("conflicting authority stores")
        # Readers derive effective revocation from ancestry and the durable source.
        # If the process stops before sweep(), every descendant is already blocked.
        tombstones.revoke(source_ref, reason, origin)
        return self.sweep(source_ref)

    def standalone_state(self):
        """(parent edges, revoked refs) for authority-free registries; empty when backed."""
        if self.authority is not None:
            return {}, frozenset()
        revoked = set(self._revoked) | {r["ref"] for r in self._rows if r["revoked"]}
        return {r["ref"]: r["source_ref"] for r in self._rows}, frozenset(revoked)

    def is_revoked(self, ref):
        """Revocation status of a derived ref (or, as a fallback, a source ref)."""
        if self.authority is not None:
            return self.authority.is_revoked(ref)
        if ref in self._revoked:
            return True
        for r in self._rows:
            if r["ref"] == ref:
                return bool(r["revoked"])
        matches = [r for r in self._rows if r["source_ref"] == ref]
        if matches:
            return any(r["revoked"] for r in matches)
        return False

    def rows(self):
        """All registered rows (with their ``revoked`` flags); reads survive sweep."""
        if self.authority is not None:
            with self.authority.transaction() as db:
                return [dict(json.loads(payload), revoked=self.authority.revoked_in(db, ref))
                        for ref, payload in db.execute("SELECT ref,payload FROM derived ORDER BY rowid")]
        return [dict(r, revoked=bool(r["revoked"] or r["ref"] in self._revoked)) for r in self._rows]

    def rows_for(self, source_ref):
        return [dict(r) for r in self.rows() if r["source_ref"] == source_ref]
