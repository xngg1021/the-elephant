"""Budgeted reads + compaction stubs (probe)."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
from pathlib import Path


def sha12(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


_BLOCK = 32768  # characters, after universal-newline translation


def _scan(path, consume):
    digest = hashlib.sha256()
    total = 0
    with Path(path).open(encoding="utf-8", newline=None) as source:
        while block := source.read(_BLOCK):
            digest.update(block.encode("utf-8"))
            consume(total, block)
            total += len(block)
    return total, digest.hexdigest()[:12]


def _page(chunk, cursor, total, checksum):
    end = cursor + len(chunk)
    return {"text": chunk, "cursor": cursor, "next_cursor": end if end < total else None,
            "total": total, "sha12": checksum}


def read_budget(path: Path, cursor: int = 0, budget: int = 2000) -> dict:
    """Read a character window; scan to EOF for a fresh total and checksum."""
    if isinstance(cursor, bool) or not isinstance(cursor, int) or cursor < 0:
        raise ValueError("cursor must be a non-negative integer")
    if isinstance(budget, bool) or not isinstance(budget, int) or budget < 0:
        raise ValueError("budget must be a non-negative integer")
    parts = []
    stop = cursor + budget

    def keep_window(offset, block):
        start = max(0, cursor - offset)
        end = min(len(block), stop - offset)
        if start < end:
            parts.append(block[start:end])

    total, checksum = _scan(path, keep_window)
    return _page("".join(parts), cursor, total, checksum)


@contextmanager
def budget_pages(path: Path, budget: int = 2000, *, temporary_file):
    """Iterate one verified snapshot. Pass tempfile.TemporaryFile for disk backing.

    Context entry reads the entire source; iteration reads only the spool. The
    factory must return a fresh private seekable file. Scope exit closes it,
    even on early exit. Memory scales with the page size, disk with input size.
    """
    if isinstance(budget, bool) or not isinstance(budget, int) or budget <= 0:
        raise ValueError("budget must be a positive integer")
    with temporary_file(mode="w+", encoding="utf-8", newline="\n") as spool:
        total, checksum = _scan(path, lambda _, block: spool.write(block))
        spool.seek(0)

        def pages():
            pos = 0
            while True:
                chunk = spool.read(min(budget, total - pos))
                yield _page(chunk, pos, total, checksum)
                pos += len(chunk)
                if pos == total:
                    return

        yield pages()


def make_stub(name: str, text: str) -> str:
    return f"[chain doc {name} sha256:{sha12(text)} — re-read with memory(action=\"read\", doc=\"{name}\")]"


def stub_matches(name: str, text: str, stub: str) -> bool:
    return stub == make_stub(name, text)
