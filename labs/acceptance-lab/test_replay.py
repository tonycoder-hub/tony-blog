import unittest
from itertools import product

from replay import shared_slot, handoff


class AcceptanceTests(unittest.TestCase):
    def test_missed_samples(self):
        rows = shared_slot('B')['schedules']
        self.assertEqual(len({tuple(r['events']) for r in rows}), 15)
        missed = [''.join(v for v, _ in r['observations']) for r in rows
                  if r['contaminated'] and r['endpoints_accepted']]
        self.assertCountEqual(missed, ['ABBA', 'ABAA', 'AABA'])
        self.assertFalse(any(r['contaminated'] and r['epoch_accepted'] for r in rows))
        self.assertEqual(sum(not r['contaminated'] and not r['epoch_accepted']
                             for r in rows), 5)

    def test_same_version_rewrites(self):
        rows = shared_slot('A')['schedules']
        self.assertTrue(all(r['endpoints_accepted'] for r in rows))
        self.assertEqual(sum(not r['epoch_accepted'] for r in rows), 12)

    def test_uncounted_writes(self):
        rows = shared_slot('B', False)['schedules']
        self.assertEqual(sum(r['epoch_accepted'] and r['contaminated'] for r in rows), 3)

    def test_all_batches_and_mixed_failures(self):
        data = handoff()
        self.assertEqual(data['batches'], dict(receipt_only_pass=27, any_mismatch=19,
                                              unresolved_without_mismatch=7, all_verified=1))
        rows = [tuple(c['results']) for c in data['cases']]
        self.assertCountEqual(rows, product(('pass', 'mismatch', 'unknown'), repeat=3))
        self.assertEqual(sum('mismatch' in r and 'unknown' in r for r in rows), 12)
