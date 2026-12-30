"""Exercise the twelve-unit rebuild against the actual pinned PA enroll/selection inputs."""
from pathlib import Path
import json,unittest
import geopandas as gp
import numpy as np
import shapely
from enacted_repair import projected,digest

HERE=Path(__file__).resolve().parent
class BlockRepairTests(unittest.TestCase):
    def test_count_roster_and_gate(self):
        gate=json.loads((HERE/'PA-block-gate.json').read_text())
        src=HERE/'followup-bundles/PA'
        bundle=HERE/'block-repair-bundles'/digest(src/'controls.json')/'PA'
        receipt=json.loads((bundle/'enacted-repair.json').read_text())
        self.assertTrue(all(c['status']=='pass' for c in gate['checks'].values()))
        self.assertEqual(digest(bundle/'controls.json'),gate['identity']['inputs']['controls.json'])
        self.assertEqual(len(receipt['attempts']),12)
        blocks=[b for row in receipt['attempts'] for b in row['blocks']]
        self.assertEqual(len(blocks),len(set(blocks)))
        self.assertEqual(len(blocks),750)
        units=gp.read_file(bundle/'units.gpkg').set_index('unit_id',verify_integrity=True)
        self.assertTrue(projected(units).is_valid.all())
        self.assertEqual(receipt['after']['Carter']['mean_polsby_popper'],gate['compactness_floor'])
    def test_surcharge_trace_uses_identical_unit_order(self):
        cache=HERE/'mmap-bundles/PA/bundle'
        selection=HERE.parent/'surcharge-selection/geography-bundles/PA'
        np.testing.assert_array_equal(np.load(cache/'units.npy'),np.load(selection/'units.npy'))
