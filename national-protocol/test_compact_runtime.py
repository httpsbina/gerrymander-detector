"""Exact mixed-geometry scoring and read-only compact input regression checks."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import shapely
from shapely.geometry import box
from compact_runtime import Compact, NumericShapes, build, geographic_arrays
from protocol import Inputs, P
from test_protocol import fixture


class NumericTests(unittest.TestCase):
    def test_all_unions_with_overlaps_and_linear_remnants(self):
        shapes=np.array([box(0,0,3,2),box(1,0,4,2),box(2,1,4,3),
                         shapely.GeometryCollection([box(4,0,5,1),shapely.LineString([(4,1),(3,2)])])])
        arrays=geographic_arrays(SimpleNamespace(geometry=shapes))
        score=NumericShapes(arrays.__getitem__,sorted(int(k.split('_')[1]) for k in arrays if k.startswith('members_')))
        for mask in range(1,2**len(shapes)):
            labels=np.array([mask>>i&1 for i in range(len(shapes))])
            union=shapely.union_all(shapes[labels==1])
            self.assertAlmostEqual(score.compactness(labels,1),4*np.pi*union.area/union.length**2)

    def test_readonly_arrays_parity_and_integrity(self):
        with TemporaryDirectory() as tmp,patch.dict(P,silhouette_size=128):
            root=Path(tmp)
            original=Inputs(fixture(root),root)
            bundle=root/'compact'
            build(original,bundle)
            compact=Compact(bundle)
            for a in (compact.mass,compact.xy,compact.distances,compact.pop,compact._shapes.area):
                self.assertIsInstance(a,np.memmap)
                self.assertFalse(a.flags.writeable)
            for labels in (original.refs['current'],original.refs['current'][::-1]):
                left,right=original.score_full(labels),compact.score(labels)
                self.assertEqual(left.keys(),right.keys())
                for metric in left:self.assertAlmostEqual(left[metric],right[metric],places=12)
            with (bundle/'mass.npy').open('ab') as f:f.write(b'changed')
            with self.assertRaisesRegex(ValueError,'Changed array'):Compact(bundle)


class CompactDispatchTests(unittest.TestCase):
    def test_existing_tier_uses_pinned_worker(self):
        import json
        from compact_dispatch import stage_script
        from protocol import digest
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            archive=root/'compact-source'/'example'
            archive.mkdir(parents=True)
            script=archive/'compact_dispatch.py'
            script.write_text('# pinned worker\n')
            (root/'compact-execution.json').write_text(json.dumps(
                dict(implementation='example',dispatcher=digest(script))))
            self.assertEqual(stage_script(root),script)
            script.write_text('# changed\n')
            with self.assertRaisesRegex(ValueError,'Archived dispatcher differs'):stage_script(root)

    def test_start_failure_holds_only_affected_tier(self):
        import csv
        import compact_dispatch as runner
        with TemporaryDirectory() as tmp:
            project=Path(tmp)
            repo=project/'national-protocol'
            logs=repo/'results'
            logs.mkdir(parents=True)
            path=repo/'status.csv'
            path.write_text('state,tier,status\nNC,baseline,queued\nNC,compactness,queued\n')
            error=logs/'startup.log'
            error.write_text('fixed-seed search exhausted')
            with patch.object(runner,'HERE',repo),patch.object(runner,'PROJECT',project),patch.object(runner,'OUT',logs):
                runner.hold_start('NC','compactness',4,2000,error)
            with path.open() as f:base,compact=csv.DictReader(f)
            self.assertEqual(base['status'],'queued')
            self.assertIn('all eight chains required',compact['status'])
            self.assertTrue((logs/'NC/holds/compactness.json').is_file())
