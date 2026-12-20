"""Comparison boundary. Keep the observer independent of the sender's journal."""
from contextlib import contextmanager, nullcontext
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import uuid


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(obj):
    return hashlib.sha256(encode(obj).encode()).hexdigest()


def save(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)


def observe(root, key, payload):
    """Read actual sink files, never acknowledgements. Inconsistent bytes are ambiguous."""
    folder = root / "sink" / digest(key)
    try:
        files = list(folder.glob("*.out"))
        if not files:
            return "absent", 0
        good = len(files) == 1 and files[0].read_bytes() == encode(payload).encode()
        return ("delivered" if good else "unknown"), len(files)
    except OSError:
        return "unknown", None


def screen(text):
    """Synthetic marker scan. No production threat detection."""
    return ["marker"] if "BLOCK" in text else []


@contextmanager
def exclusive(path):
    """Only participating synthetic hosts share this transaction."""
    db = sqlite3.connect(path, timeout=8, isolation_level=None)
    try:
        db.execute("BEGIN IMMEDIATE")
        yield
        db.commit()
    finally:
        db.close()


class Gate:
    def __init__(self, root, arm):
        self.root, self.arm = root, arm
        self.native = arm in ("B", "C")
        self.extra = arm in ("C", "D")
        if self.native:
            proto = str(Path(__file__).resolve().parents[2] / "proto")
            if proto not in sys.path:
                sys.path.insert(0, proto)
            from fams.authority import Tombstones
            from fams.derived import DerivedRegistry
            from fams.guard import PreActionGuard
            from fams.index import FailureIndex
            self.store = Tombstones(root / "revocations")
            self.derived = DerivedRegistry(self.store)
            self.index = FailureIndex()
            self.guard = PreActionGuard(self.index, self.store, self.derived)

    def mark(self, ref):
        return self.root / "invalid" / digest(ref)

    def lock(self):
        return exclusive(self.root / "dispatch.db") if self.extra else nullcontext()

    def withdraw(self, ref, reason="withdrawn"):
        with self.lock():
            save(self.mark(ref), encode([ref, reason]))
            if self.native:
                self.store.revoke(ref, reason, "source-owner")

    def send(self, key, refs, payload, after_policy=None, crash=False):
        trace = []
        def step(name):
            trace.append([name, time.monotonic_ns()])

        outcome = dict(policy="allow", state="pending", trace=trace)
        if self.native:
            from fams.authority import RevokedWrite
            from fams.host import Host, ThreatBlocked, write_doc
            try:
                self.derived.register(key, "summary", refs[0])
            except ValueError:
                if not any(r["ref"] == key for r in self.derived.rows_for(refs[0])):
                    raise
            except RevokedWrite:
                outcome.update(policy="block", state="withdrawn")
                return outcome
            outcome["policy"] = self.guard.check("dispatch", key).action
        step("policy")
        if outcome["policy"] == "block" or self.mark(refs[0]).exists():
            outcome.update(state="withdrawn")
            return outcome
        if after_policy:
            after_policy()
            step("barrier_released")

        def commit(path, text):
            step("callback")
            save(path, text)
            step("replaced")
            outcome.update(state="sent")
            if crash:
                os._exit(73)

        dest = self.root / "sink" / digest(key) / (uuid.uuid4().hex + ".out")
        content = encode(payload)
        with self.lock():
            if self.extra:
                step("supplementary_check")
                if any(self.mark(ref).exists() for ref in refs[1:]):
                    outcome.update(state="withdrawn")
                    return outcome
                status, _ = observe(self.root, key, payload)
                if status != "absent":
                    outcome.update(state="recovered" if status == "delivered" else "manual")
                    return outcome
            if self.native:
                try:
                    write_doc(Host(commit, screen, authority=self.store), dest, content,
                              source_ref=key, source_version=0)
                except RevokedWrite:
                    step("authority_rejected")
                    outcome.update(state="withdrawn")
                except ThreatBlocked:
                    outcome.update(state="scan")
            elif screen(content):
                outcome.update(state="scan")
            else:
                commit(dest, content)
            return outcome
