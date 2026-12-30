import unittest

import numpy as np

from audit_wave import electoral_metrics
from prepare_votes import allocate


class MeasurementTest(unittest.TestCase):
    def test_vap_weights_conserve_integer_votes_and_resolve_ties_in_order(self):
        self.assertEqual(allocate(5, [0, 1, 1, 1]).tolist(), [0, 2, 2, 1])
        self.assertEqual(allocate(0, [0, 0]).tolist(), [0, 0])
        with self.assertRaises(ValueError):
            allocate(1, [0, 0])

    def test_odd_district_majority_and_tied_seats(self):
        # Statewide parity; the 9th seat tips at exactly 50 percent.
        votes = [[6, 4], [4, 6]] * 8 + [[5, 5]]
        arr = np.array([votes])
        data = np.concatenate([arr, arr], axis=2)
        result = electoral_metrics(data)
        for election in ("President", "US Senate"):
            self.assertEqual(result[f"{election} observed seats"].item(), 8)
            self.assertEqual(result[f"{election} parity seats"].item(), 8)
            self.assertEqual(result[f"{election} majority threshold (%)"].item(), 50)
            self.assertEqual(result[f"{election} largest continuous 1.5-point gain"].item(), 8)
