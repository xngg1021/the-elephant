"""A fresh verifier must catch damage even to an internally consistent wrapper."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

from boundary import digest, encode


class Batch(unittest.TestCase):
    def test_independent(self):
        import batch
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)
            batch.solve(folder, 3, self.binary)
            self.assertEqual(batch.verify(folder, 3)["matched"], 3)
            path = folder / "0000/expo/1.json"
            item = json.loads(path.read_bytes())
            root = path.parents[1]
            for file in (root / "merged" / item["outputs"]["page"]["file"],
                         root / item["request"]["art"], root / item["request"]["catalog"],
                         root / item["request"]["file"]):
                with self.subTest(asset=file.suffix):
                    data = file.read_bytes()
                    file.unlink()
                    try:
                        with self.assertRaises(AssertionError):
                            batch.verify(folder, 3)
                    finally:
                        file.write_bytes(data)
            extra = root / "sink" / "unrelated" / "duplicate.out"
            extra.parent.mkdir()
            extra.write_text("unlinked")
            with self.assertRaises(AssertionError):
                batch.verify(folder, 3)
            extra.unlink()
            for change in ({"revision": True}, {"job": "other"}, {"key": "different"},
                           {"approval": item["approval"] | {"reviewer": "clerk"}}):
                path.write_text(encode(item | change))
                with self.assertRaises(AssertionError):
                    batch.verify(folder, 3)
            item["outputs"]["handoff"]["cents"] += 1
            item["steps"]["handoff"]["output"] = digest(item["outputs"]["handoff"])
            path.write_text(encode(item))
            with self.assertRaises(AssertionError):
                batch.verify(folder, 3)


if __name__ == "__main__":
    Batch.binary = Path(sys.argv.pop(1)).resolve()
    unittest.main()
