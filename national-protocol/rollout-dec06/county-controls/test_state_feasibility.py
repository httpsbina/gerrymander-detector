from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
import hashlib
import json

import state_feasibility as trial


class FeasibilityTest(TestCase):
    def test_cutoff_and_distinct_starts(self):
        self.assertEqual(trial.classify(999,list(range(8))), 'infeasible')
        self.assertEqual(trial.classify(1000,list(range(8))), 'qualified')
        self.assertIn('missing', trial.classify(1000,list(range(7))))

    def test_finalize_tiers_independently(self):
        def digest(p):
            return hashlib.sha256(p.read_bytes()).hexdigest()
        def save(p, x):
            p.write_text(json.dumps(x))
        campaign=SimpleNamespace(digest=digest,read=lambda p:json.loads(p.read_text()))
        with TemporaryDirectory() as folder:
            root=Path(folder)
            (root/'manifest.json').write_text('{}')
            pin=digest(root/'manifest.json')
            proof=dict(manifest=pin,release_sha256='release',identity={'inputs':{}})
            state='ID'
            identity=dict(scope='post-baseline feasibility',state=state,weight=0.75,bundle=pin,
                          release='release',runner=digest(Path(trial.__file__)))
            for i in range(8):
                chain=root/state/f'chain-{i}'
                head=chain/'00003000/receipt.json'
                head.parent.mkdir(parents=True)
                save(head,{'chain':i})
                save(chain/'qualifying.json',dict(chain=i,identity=identity,head=digest(head),retained=2500,
                     hits=dict(compactness=125,counties=124),starts={t:{'chain':i} for t in trial.TIERS}))
            data=SimpleNamespace(pp_floor=.2,split_cap=3,hashes={})
            with (patch.object(trial,'TRIALS',root),patch.object(trial,'enrolled_order',return_value=[state]),
                  patch.object(trial,'dispatched',return_value=True),patch.object(trial,'release_tiers',Mock())):
                trial.run(state,None,data,proof,root,campaign,None,save)
            result=campaign.read(root/state/'result.json')
            self.assertEqual(result['retained'],20000)
            self.assertEqual(result['tiers']['compactness']['status'],'qualified')
            self.assertEqual(result['tiers']['counties']['status'],'infeasible')
            self.assertFalse((root/state/'counties-starts.json').exists())
