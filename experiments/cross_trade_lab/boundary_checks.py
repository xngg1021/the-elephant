"""Behavioral controls also runnable in the native environment."""
from concurrent.futures import ThreadPoolExecutor
import tempfile
from pathlib import Path
import threading
import unittest

from boundary import Gate, observe


def gap(gate, key, refs, payload, change):
    barrier = threading.Barrier(2, timeout=8)

    def permission():
        barrier.wait()
        barrier.wait()

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(gate.send, key, refs, payload, permission)
        barrier.wait()
        if change:
            gate.withdraw(change)
        barrier.wait()
        return future.result(timeout=10)


class Boundary(unittest.TestCase):
    def test_gaps(self):
        for arm in "ABCD":
            for target in (None, "parent", "extra", "unrelated"):
                with self.subTest(arm=arm, target=target), tempfile.TemporaryDirectory() as td:
                    root = Path(td)
                    gate = Gate(root, arm)
                    result = gap(gate, "item", ["parent", "extra"], {}, target)
                    blocked = (arm in "BC" and target == "parent") or (arm in "CD" and target == "extra")
                    self.assertEqual(result["policy"], "allow")
                    self.assertEqual(observe(root, "item", {})[1], int(not blocked))
                    self.assertEqual(result["state"], "withdrawn" if blocked else "sent")
                    self.assertEqual(gate.send("other", ["independent"], {})["state"], "sent")

    def test_scanner_and_history(self):
        with tempfile.TemporaryDirectory() as td:
            gate = Gate(Path(td), "B")
            self.assertEqual(gate.send("bad", ["main"], {"v": "BLOCK"})["state"], "scan")
            gate.withdraw("main")
            self.assertEqual(gate.send("bad", ["main"], {})["policy"], "block")
            self.assertTrue(gate.derived.rows()[0]["revoked"])
            self.assertEqual(observe(Path(td), "bad", {})[1], 0)


if __name__ == "__main__":
    unittest.main()
