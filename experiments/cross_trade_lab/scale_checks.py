"""Reject a drifted result even when its wrapper digest is recomputed."""
import unittest
from pathlib import Path
import tempfile


class Scale(unittest.TestCase):
    def test_small(self):
        from scale import batch, verify
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)
            result = batch(folder, 3)
            self.assertEqual(result["n"], 3)
            self.assertEqual(verify(folder, 3)["matched"], 3)
            path = folder / "0000" / "fair" / "1.json"
            import json
            row = json.loads(path.read_bytes())
            row["outputs"]["choice"]["cents"] = -1
            from boundary import digest, encode
            row["steps"]["choice"]["output"] = digest(row["outputs"]["choice"])
            path.write_text(encode(row))
            with self.assertRaises(AssertionError):
                verify(folder, 3)


if __name__ == "__main__":
    unittest.main()
