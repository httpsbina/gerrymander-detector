import unittest

import pandas as pd

from paper.geographic_continue import GEOGRAPHIC
from paper.verify_geographic_freeze import require_archive_coverage, require_geographic_screens


class GeographicFreezeVerificationTest(unittest.TestCase):
    def test_coverage_uses_manifest_cohorts_and_rejects_duplicate_steps(self):
        definitions = {"old": {"seeds": [13]}, "new": {"seeds": [29]}}
        table = pd.DataFrame(
            [("demo", group, seed, step)
             for group, seed in (("old", 13), ("new", 29)) for step in (19, 39)],
            columns=["state", "group", "seed", "step"],
        )
        self.assertEqual(require_archive_coverage(table, definitions, "demo", 40, 20).tolist(), [19, 39])
        table.loc[0, "step"] = 39
        with self.assertRaisesRegex(ValueError, "duplicated steps"):
            require_archive_coverage(table, definitions, "demo", 40, 20)

    def test_configured_warmup_controls_geographic_screen(self):
        report = {
            "cohorts": {"joint": {}, "old": {}, "new": {}},
            "geographic_screens_pass": True,
            "all_diagnostics_finite": True,
            "warmup_sensitivity": {
                f"{group}:{burn}": {
                    metric: {key: {"status": "finite", "value": value}
                             for key, value in (("rhat", 1.005), ("bulk_ess", 800.0),
                                                ("tail_ess", 900.0), ("mcse_mean", .02))}
                    for metric in GEOGRAPHIC
                }
                for group in ("joint", "old", "new") for burn in (0, 250, 500, 1000)
            },
        }
        counts = {"old": 3, "new": 3}
        require_geographic_screens(report, counts, 500)
        report["warmup_sensitivity"]["joint:250"]["silhouette"]["bulk_ess"]["value"] = 599
        require_geographic_screens(report, counts, 500)
        report["warmup_sensitivity"]["joint:500"]["silhouette"]["bulk_ess"]["value"] = 599
        with self.assertRaisesRegex(ValueError, "joint at warmup 500"):
            require_geographic_screens(report, counts, 500)
