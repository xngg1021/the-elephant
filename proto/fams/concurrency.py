"""Generation/sequence-checked concurrency primitives (probe).

Three small guards against "I acted on a stale view" bugs:

  * VersionedStore -- optimistic concurrency; a write based on a stale read
    (lost update) is refused with ``StaleGeneration``.
  * ToolRegistry -- a toolset snapshot taken at the start of a turn must still
    be current when a mutation is applied, else ``PhantomTool``.
  * AppendLog -- appends must arrive in exact sequence order, else ``Reorder``.
"""
from __future__ import annotations

import copy
import threading


class ConcurrencyError(Exception):
    """Base class for the three concurrency guards."""


class StaleGeneration(ConcurrencyError):
    pass


class PhantomTool(ConcurrencyError):
    pass


class Reorder(ConcurrencyError):
    pass


class VersionedStore:
    def __init__(self, data):
        self._data = copy.deepcopy(data)
        self._generation = 0
        self._lock = threading.Lock()

    def read(self):
        """Return ``(generation, data)`` for the current state.

        The data is a copy: mutating the returned value must not change the
        store behind the caller's back (that would bypass generation checks).
        """
        with self._lock:
            return (self._generation, copy.deepcopy(self._data))

    def write(self, expected_generation, mutator):
        """Apply ``mutator(data) -> new_data`` only if generation still matches.

        A generation mismatch means someone else committed between this
        reader's read and its write: a lost update, refused. The generation
        check and the mutation are one atomic section — two concurrent writers
        with the same expected generation cannot both commit.
        """
        with self._lock:
            if expected_generation != self._generation:
                raise StaleGeneration(
                    f"expected generation {expected_generation}, store is at {self._generation}"
                )
            stored = copy.deepcopy(mutator(copy.deepcopy(self._data)))
            snapshot = copy.deepcopy(stored)
            self._data = stored
            self._generation += 1
            return (self._generation, snapshot)


class ToolRegistry:
    def __init__(self, tools=None):
        self._tools = copy.deepcopy(dict(tools or {}))
        self._generation = 0
        self._lock = threading.Lock()

    def snapshot(self):
        """Return ``(generation, tools)`` captured at the start of a turn."""
        with self._lock:
            return (self._generation, copy.deepcopy(self._tools))

    def apply(self, expected_generation, mutator):
        """Apply ``mutator(tools) -> new_tools`` only if the toolset is unchanged.

        If the registry changed since the snapshot (a tool added/removed), the
        tool the model planned to call may no longer exist -- a phantom tool.
        The check and mutation are one atomic section.
        """
        with self._lock:
            if expected_generation != self._generation:
                raise PhantomTool(
                    f"toolset changed mid-turn (expected generation {expected_generation}, "
                    f"now {self._generation}); referenced tools may be phantom"
                )
            stored = copy.deepcopy(mutator(copy.deepcopy(self._tools)))
            snapshot = copy.deepcopy(stored)
            self._tools = stored
            self._generation += 1
            return (self._generation, snapshot)

    def register(self, name, tool):
        """Out-of-band change (simulates the toolset shifting mid-turn)."""
        with self._lock:
            self._tools[name] = copy.deepcopy(tool)
            self._generation += 1
            return (self._generation, copy.deepcopy(self._tools))

    def unregister(self, name):
        with self._lock:
            self._tools.pop(name, None)
            self._generation += 1
            return (self._generation, copy.deepcopy(self._tools))

    def tools(self):
        with self._lock:
            return copy.deepcopy(self._tools)


class AppendLog:
    def __init__(self, start=0):
        self._entries = []
        self._next = start
        self._lock = threading.Lock()

    def append(self, sequence, record):
        """Append ``record`` at ``sequence``; refuse gaps, duplicates, reordering."""
        with self._lock:
            if sequence != self._next:
                raise Reorder(f"expected sequence {self._next}, got {sequence}")
            self._entries.append((sequence, record))
            self._next += 1
            return sequence

    def entries(self):
        return list(self._entries)

    def records(self):
        return [record for _, record in self._entries]
