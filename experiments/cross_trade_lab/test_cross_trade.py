"""Native seat: execute standard-library controls without loading optional wheels."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys

LAB = Path(__file__).resolve().parent


def test_boundary_controls():
    subprocess.run([sys.executable, str(LAB / "boundary_checks.py")], check=True, timeout=60)


def test_handoff_controls():
    subprocess.run([sys.executable, str(LAB / "flow_checks.py")], check=True, timeout=60)


def test_frozen_files():
    root = LAB.parents[1]
    files = {p.relative_to(root).as_posix() for p in (root / "proto/fams").glob("*.py")}
    files.update((LAB / name).relative_to(root).as_posix() for name in ("flow.py", "boundary.py"))
    for line in (LAB / "freeze.sha256").read_text().splitlines():
        checksum, path = line.split("  ")
        assert sha256((root / path).read_bytes()).hexdigest() == checksum
        files.remove(path)
    assert not files


def test_authority_controls():
    subprocess.run([sys.executable, str(LAB / "symmetry_checks.py"),
                    "Symmetry.test_direct_secondary", "Symmetry.test_other_keys"], check=True, timeout=60)
