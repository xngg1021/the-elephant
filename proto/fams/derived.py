"""Derived-artifact revocation registry (probe).

When an authoritative source is tombstoned, every artifact derived from it
(summary, embedding, profile) becomes stale and must be flagged revoked --
while the rows themselves remain readable. Revocation here is a flag, not a
deletion: reads still return the rows, they just carry ``revoked=True``.
"""
from __future__ import annotations

from copy import deepcopy
import json
from .authority import RevokedWrite, Tombstones

KINDS = frozenset({"summary", "embedding", "profile"})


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
                # A failed copy must roll back the insert too.
                return deepcopy(row)
        if any(r["ref"] == ref for r in self._rows):
            raise ValueError(f"derived ref {ref!r} is already registered")
        if source_ref in self._revoked or any(r["ref"] == source_ref and r["revoked"] for r in self._rows):
            raise RevokedWrite(f"source {source_ref!r} is revoked")
        row = {"ref": ref, "kind": kind, "source_ref": source_ref, "revoked": False}
        row.update(deepcopy(metadata))
        result = deepcopy(row)
        self._rows.append(row)
        return result

    def sweep(self, source_ref):
        """Retire the source and its descendants; count reachable derived rows.

        Direct sweeps do not create attributed tombstones. Use revoke_with()
        to record a reason and origin.

        A derived artifact can itself be a source for further artifacts, so the
        sweep walks the whole downstream closure (BFS over ``source_ref``
        chains), not just direct children. Idempotent: a second sweep returns
        the same count and deletes nothing.
        """
        if self.authority is not None:
            with self.authority.transaction() as db:
                db.execute("INSERT INTO swept_sources VALUES (?) ON CONFLICT(ref) DO NOTHING", (source_ref,))
                descendants = db.execute(
                    "WITH RECURSIVE ds(ref) AS (SELECT ref FROM derived WHERE parent=? UNION "
                    "SELECT d.ref FROM derived d JOIN ds ON d.parent=ds.ref) SELECT ref FROM ds",
                    (source_ref,),
                ).fetchall()
                db.executemany("UPDATE derived SET swept=1 WHERE ref=?", descendants)
                return len(descendants)
        self._revoked.add(source_ref)
        children = {}
        for row in self._rows:
            children.setdefault(row["source_ref"], []).append(row)

        count = 0
        frontier = [source_ref]
        while frontier:
            next_frontier = []
            for parent in frontier:
                # Consume each bucket once, even if a cycle revisits the source.
                for row in children.pop(parent, ()):
                    row["revoked"] = True
                    self._revoked.add(row["ref"])
                    next_frontier.append(row["ref"])
                    count += 1
            frontier = next_frontier
        return count

    def revoke_with(self, tombstones, source_ref, reason, origin):
        """Tombstone the authoritative source and cascade-revoke its downstream closure.

        ``tombstones`` is a ``Tombstones`` instance; the source row is appended
        there (writes refused for it afterwards) and every derived artifact in
        the transitive closure is flagged revoked here.
        """
        if self.authority is None:
            # Fail closed BEFORE any durable write: an in-memory row whose parent
            # disagrees with the durable store must not be silently discarded.
            with tombstones.transaction() as db:
                for row in self._rows:
                    existing = db.execute("SELECT parent FROM derived WHERE ref=?", (row["ref"],)).fetchone()
                    if existing and existing[0] != row["source_ref"]:
                        raise ValueError(
                            f"conflicting derived parentage for {row['ref']!r}: "
                            f"durable {existing[0]!r} vs in-memory {row['source_ref']!r}"
                        )
            migrated_swept = {row["ref"] for row in self._rows if row["revoked"] or row["ref"] in self._revoked}
            prior_revoked = sorted(ref for ref in self._revoked if ref not in migrated_swept and ref != source_ref)
            with tombstones.transaction() as db:
                # Migrating a previous sweep must not borrow this request's attribution.
                db.executemany("INSERT INTO swept_sources VALUES (?) ON CONFLICT(ref) DO NOTHING",
                               ((ref,) for ref in prior_revoked))
                for row in self._rows:
                    # Re-check inside the migration transaction: a conflicting durable
                    # registration inserted after the pre-check must still fail closed.
                    existing = db.execute("SELECT parent FROM derived WHERE ref=?", (row["ref"],)).fetchone()
                    if existing and existing[0] != row["source_ref"]:
                        raise ValueError(
                            f"conflicting derived parentage for {row['ref']!r}: "
                            f"durable {existing[0]!r} vs in-memory {row['source_ref']!r}"
                        )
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

    @staticmethod
    def _all_rows_in(authority, db):
        rows = db.execute("SELECT ref,parent,swept OR 0,payload FROM derived ORDER BY rowid").fetchall()
        if not rows:
            return []
        revoked = {r["ref"] for r in authority.rows()}
        revoked.update(ref for ref, in db.execute("SELECT ref FROM swept_sources"))
        children = {}
        for ref, parent, swept, _ in rows:
            # The original SQL ancestry join never matches a NULL ref.
            if ref is not None:
                children.setdefault(parent, []).append(ref)
                if swept:
                    revoked.add(ref)

        # Propagate from all seeds together. A ref enters the stack at most
        # once, even in a cycle or when several seeds share descendants.
        pending = list(revoked)
        while pending:
            for child in children.get(pending.pop(), ()):
                if child not in revoked:
                    revoked.add(child)
                    pending.append(child)
        return [dict(json.loads(payload), revoked=ref in revoked) for ref, _, _, payload in rows]

    @staticmethod
    def _durable_rows(authority, where="", parameters=()):
        with authority.transaction() as db:
            # Only the stock ancestry policy is equivalent to bulk propagation.
            # An override may grant or deny a row independently of its parent.
            if not where and all(getattr(getattr(authority, name, None), "__func__", None)
                                 is getattr(Tombstones, name) for name in
                                 ("revoked_with_snapshot", "revoked_in", "_revoked", "ancestors_in")):
                return DerivedRegistry._all_rows_in(authority, db)
            rows = db.execute("SELECT ref,payload FROM derived " + where + " ORDER BY rowid", parameters)
            result = []
            tombs = None
            for ref, payload in rows:
                if tombs is None:
                    tombs = {r["ref"] for r in authority.rows()}
                result.append(dict(json.loads(payload), revoked=authority.revoked_with_snapshot(db, ref, tombs)))
            return result

    def rows(self):
        """All registered rows (with their ``revoked`` flags); reads survive sweep."""
        if self.authority is not None:
            return self._durable_rows(self.authority)
        return [deepcopy(dict(r, revoked=bool(r["revoked"] or r["ref"] in self._revoked)))
                for r in self._rows]

    def rows_for(self, source_ref):
        # SQLite TEXT affinity alone cannot distinguish 7 from "7".
        if self.authority is not None and isinstance(source_ref, str):
            rows = self._durable_rows(self.authority, "WHERE parent=?", (source_ref,))
        else:
            rows = self.rows()
        return [r for r in rows if r["source_ref"] == source_ref]
