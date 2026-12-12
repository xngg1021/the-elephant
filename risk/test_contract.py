import unittest
from contract import check_text, check_source, check_line, check_heads, require_scope


class GateTests(unittest.TestCase):
    def test_stale_or_missing_head(self):
        for live in ({'dev': 'old'}, {}, {'dev': 'new', 'extra': 'old'}):
            with self.assertRaises(ValueError):
                check_heads({'dev': 'new'}, live)

    def test_out_of_scope(self):
        with self.assertRaises(ValueError):
            require_scope(['kernel/probes.py', 'bot/watch.py'])

    def test_text(self):
        for data in (b'x\r\n', b'\xef\xbb\xbfx', b'\xff'):
            with self.assertRaises(ValueError):
                check_text(data)

    def test_no_implicit_production_text(self):
        for src in ('p.read_text()', 'p.write_text(data)', 'open(path).read()'):
            with self.assertRaises(ValueError):
                check_source(src)
        check_source('p.read_text(encoding="utf-8")')
        check_source('open(path, "rb")')

    def test_diff_metadata_is_not_source(self):
        check_line('@pytest.mark.parametrize')
        with self.assertRaises(ValueError):
            check_line('fixture' + '@' + 'example.test')


if __name__ == '__main__':
    unittest.main()
