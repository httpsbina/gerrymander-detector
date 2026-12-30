import unittest

import numpy as np
import pandas as pd

from build import pair, rank_summary, verify_coverage


class PairedFreezeTest(unittest.TestCase):
    def test_pairing_matches_identities_with_reordered_tables(self):
        left = pd.DataFrame({"seed": [1, 2], "step": [599, 599], "plan_hash": ["a", "b"]})
        right = left.iloc[::-1].assign(seats=[4, 2])
        self.assertEqual(pair(left, right, ["seats"]).seats.tolist(), [2, 4])
        right.loc[right.seed == 2, "plan_hash"] = "wrong"
        with self.assertRaisesRegex(ValueError, "identities differ"):
            pair(left, right, ["seats"])

    def test_only_manifest_cohorts_and_post_warmup_checkpoints_are_accepted(self):
        definitions = {"older": {"seeds": [1], "steps": 700, "warmup": 500}}
        draws = pd.DataFrame({"cohort": ["older", "older"], "seed": [1, 1], "step": [699, 599]})
        verify_coverage(draws, definitions)
        with self.assertRaisesRegex(ValueError, "Unexpected steps"):
            verify_coverage(draws.assign(step=[699, 499]), definitions)

    def test_rank_preserves_ties_and_reports_constant_indicator(self):
        samples = np.array([[2, 3, 3, 4], [2, 2, 3, 4]])
        entry = rank_summary(samples, 4)
        self.assertEqual((entry["below"], entry["tied"], entry["above"]), (6, 2, 0))
        self.assertEqual(entry["at_or_below_fraction"], 1)
        self.assertIsNone(entry["rank_mcse"])
        self.assertEqual(entry["rank_mcse_status"], "constant indicator")
