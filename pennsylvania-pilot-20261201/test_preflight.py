import unittest

import geopandas as gpd
import pandas as pd
from shapely.geometry import MultiPolygon, box

from geography import connected_parts
from preflight import reconcile_ids
from validate_topology import shared_boundary_evidence


class PilotInputTest(unittest.TestCase):
    def test_precision_gap_recovers_a_rook_boundary(self):
        evidence = shared_boundary_evidence(box(0, 0, 5, 5), box(5 + 1e-8, 0, 10, 5))
        self.assertEqual(evidence["original_shared_boundary_m"], 0)
        for result in evidence["precision_sensitivity"]:
            self.assertAlmostEqual(result["first_to_second_m"], 5)
            self.assertAlmostEqual(result["second_to_first_m"], 5)

    def test_corner_or_wider_gap_does_not_recover_a_rook_boundary(self):
        for candidate in (box(5, 5, 10, 10), box(5.001, 0, 10, 5)):
            with self.subTest(candidate=candidate), self.assertRaisesRegex(ValueError, "absent or unstable"):
                shared_boundary_evidence(box(0, 0, 5, 5), candidate)

    def test_assignment_requires_full_unique_geography_coverage(self):
        blocks = pd.DataFrame({"GEOID20": ["42001", "42002"], "POP20": [0, 12]})
        assignment = pd.DataFrame({"GEOID20": ["42002", "42001"], "CONG_DIST": [2, 1]})
        merged = reconcile_ids(blocks, assignment, "POP20")
        self.assertEqual(merged.set_index("GEOID20").loc["42001", "POP20"], 0)
        with self.assertRaisesRegex(ValueError, "IDs differ"):
            reconcile_ids(blocks, assignment.iloc[:1], "POP20")

    def test_disconnected_same_precinct_blocks_are_separate_graph_parts(self):
        frame = gpd.GeoDataFrame(
            {"GEOID20": ["one", "two", "three"], "unit": ["a", "a", "b"],
             "P0010001": [0, 12, 5], "CONG_DIST": [1, 1, 2], "FIPS": ["001"] * 3},
            geometry=[box(0, 0, 1, 1), box(2, 0, 3, 1), box(1, 0, 2, 1)],
        )
        blocks, units = connected_parts(frame)
        self.assertEqual(len(units), 3)
        self.assertEqual(sorted(units.TOTPOP), [0, 5, 12])
        self.assertEqual(blocks.UNIQUE_ID.nunique(), 3)

    def test_whole_block_population_is_not_allocated_across_components(self):
        frame = gpd.GeoDataFrame(
            {"GEOID20": ["split"], "unit": ["a"], "P0010001": [12],
             "CONG_DIST": [1], "FIPS": ["001"]},
            geometry=[MultiPolygon([box(0, 0, 1, 1), box(2, 0, 3, 1)])],
        )
        with self.assertRaisesRegex(ValueError, "could not be assigned"):
            connected_parts(frame)
