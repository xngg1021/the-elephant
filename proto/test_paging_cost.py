"""Deterministic cost and behavior controls for the FAMS public operations."""
import builtins
import hashlib
import io
from pathlib import Path
import sys
import tracemalloc

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fams.retrieval import read_budget


@pytest.fixture
def large_document(tmp_path):
    # Shift a CRLF across the 64 KiB boundary and finish on a lone CR.
    suffix = 'é\r中🌍\r\n'
    raw = 'a' * (65536 - len(suffix.encode())) + suffix
    normalized = raw.replace('\r\n', '\n').replace('\r', '\n')
    path = tmp_path / 'document'
    digest = hashlib.sha256(b'!')
    with path.open('wb') as f:
        f.write(b'!')
        for i in range(128):
            f.write((raw if i < 127 else raw[:-1]).encode())
            digest.update(normalized.encode())
    cursor = 1 + 75 * len(normalized) - 5
    return path, cursor, dict(text=normalized[-5:] + normalized[:11], cursor=cursor,
                              next_cursor=cursor + 16, total=1 + 128 * len(normalized),
                              sha12=digest.hexdigest()[:12])


def test_read_budget_bounded_requests(large_document, monkeypatch):
    path, cursor, expected = large_document

    class Reader:
        def __init__(self, stream):
            self.stream = stream

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return self.stream.__exit__(*exc)

        def __iter__(self):
            return iter(self.stream)

        def __getattr__(self, name):
            return getattr(self.stream, name)

        def read(self, size=-1):
            assert 0 <= size < 8 * 1024**2, f'unbounded document read({size})'
            return self.stream.read(size)

    def intercept(opener):
        def open_file(file, *args, **kwargs):
            stream = opener(file, *args, **kwargs)
            return Reader(stream) if file in (path, str(path)) else stream
        return open_file

    for module in (io, builtins):
        monkeypatch.setattr(module, 'open', intercept(module.open))
    assert read_budget(path, cursor=cursor, budget=16) == expected


def test_paginate_one_snapshot(tmp_path):
    import tempfile
    from fams.retrieval import budget_pages
    path = tmp_path / 'source'
    path.write_bytes(('本😀\r\n' * 20000).encode())
    wanted = [read_budget(path, i, 24000) for i in (0, 24000, 48000)]
    with budget_pages(path, 24000, temporary_file=tempfile.TemporaryFile) as pages:
        path.write_text('different', encoding='utf-8')
        assert list(pages) == wanted
    assert read_budget(path)['text'] == 'different'


def test_read_budget_peak_heap(large_document):
    path, cursor, expected = large_document
    tracing = tracemalloc.is_tracing()
    if not tracing:
        tracemalloc.start()
    try:
        tracemalloc.reset_peak()
        baseline = tracemalloc.get_traced_memory()[0]
        result = read_budget(path, cursor=cursor, budget=16)
        peak = tracemalloc.get_traced_memory()[1] - baseline
    finally:
        if not tracing:
            tracemalloc.stop()
    assert result == expected
    assert peak < 8 * 1024**2, f'{peak} traced bytes for a 16-character window'
