import unittest
from campaign import check_set, check_suite, check_origin, cells


class Contract(unittest.TestCase):
    def test_no_missing_duplicate_or_unexpected_source(self):
        wanted = sorted(cells())
        self.assertEqual(len(wanted), 15)
        check_set(wanted, wanted)
        for bad in (wanted[:-1], wanted + wanted[:1], wanted[:-1] + ['other']):
            with self.assertRaises(ValueError):
                check_set(bad, wanted)

    def test_stale_or_relabelled(self):
        meta = dict(run='a', cell='x', ledger='b')
        for field in meta:
            with self.assertRaises(ValueError):
                check_origin(dict(meta, **{field: 'wrong'}), meta)

    def test_skip_or_wrong_suite(self):
        for rc, statuses, names in [(1, [], ['a']), (0, ['skip'], ['a']), (0, [], ['b']), (0, [], ['a', 'a'])]:
            with self.assertRaises(ValueError):
                check_suite(rc, statuses, names, 1, {'a'})


if __name__ == '__main__':
    unittest.main()
