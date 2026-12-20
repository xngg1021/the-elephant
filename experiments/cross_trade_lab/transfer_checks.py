"""A route assignment must consume the current route and reject unreachable work."""
from pathlib import Path
import tempfile
import unittest


class RouteTest(unittest.TestCase):
    def test_closure(self):
        import routing
        with tempfile.TemporaryDirectory() as td:
            rows = routing.run(Path(td) / "freight")
            self.assertEqual([(r["cost"], r["writes"]) for r in rows], [(2, 1), (5, 1), (None, 0)])
            self.assertEqual(rows[1]["path"], ["dock", "hall"])


if __name__ == "__main__":
    unittest.main()
