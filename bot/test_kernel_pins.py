"""Complement pin-check's Git blob verification with the bytes tests actually see."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import unicodedata

import pytest

ROOT = Path(__file__).resolve().parents[1]


def unique_keys(pairs):
    data = dict(pairs)
    assert len(data) == len(pairs), "duplicate receipt key"
    return data


def check_paths(paths):
    seen = {}
    for name in paths:
        key = unicodedata.normalize("NFC", name.casefold())
        assert key not in seen, f"ambiguous checkout: {seen[key]} and {name}"
        seen[key] = name


def test_checkout_matches_pins():
    manifest = ROOT / "kernel/engine-manifest.txt"
    receipts = ROOT / "kernel/receipts.json"
    if os.environ.get("GITHUB_ACTIONS") == "true":
        for path in (manifest, receipts):
            name = path.relative_to(ROOT).as_posix()
            assert path.read_bytes() == subprocess.check_output(["git", "show", f"HEAD:{name}"], cwd=ROOT), name
    receipt = json.loads(receipts.read_bytes(), object_pairs_hook=unique_keys)
    paths = [s.strip() for s in manifest.read_text(encoding="utf-8").splitlines()
             if s.strip() and not s.startswith("#")]
    check_paths(paths)
    assert receipt["algorithm"] == "sha256"
    assert set(receipt["files"]) == set(paths) - {"kernel/engine-manifest.txt", "kernel/receipts.json"}
    for name, expected in receipt["files"].items():
        assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == expected, name


@pytest.mark.parametrize("other", ["CAFÉ.md", "cafe\u0301.md"])
def test_checkout_rejects_aliases(other):
    with pytest.raises(AssertionError, match="ambiguous checkout"):
        check_paths(["café.md", other])
