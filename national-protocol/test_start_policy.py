import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from types import SimpleNamespace
import numpy as np
import start_policy as policy

class Starts(TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.folder=self.root/'chain-4';self.folder.mkdir()
        self.data=SimpleNamespace(cfg={'state':'ZZ'},refs={},k=2,graph=object(),ideal=10,
            ids=[0,1],feasible=lambda labels,tier:True,audit_assignment=lambda labels:None)

    def test_retry_is_reproducible_and_logged(self):
        labels=np.array([0,1])
        for _ in range(2):
            with patch.object(policy,'ORIGINAL',side_effect=[RuntimeError('Could not find a possible cut'),labels]):
                np.testing.assert_array_equal(policy.initialize(self.data,'baseline',4,self.root),labels)
            record=json.loads((self.folder/'start-policy.json').read_text())
            self.assertEqual([r['status'] for r in record['attempts']],['failed','accepted'])
            self.assertEqual(record['actual_start_seed'],policy.recipe(record['master_seed'])[1])

    def test_ten_fresh_seeds_then_recursive_seed_part(self):
        with patch.object(policy,'ORIGINAL',side_effect=ValueError('No feasible start within the fixed initialization budget')) as ordinary,patch.object(policy.tree,'recursive_seed_part',return_value={0:0,1:1}) as fallback:
            policy.initialize(self.data,'counties',4,self.root)
        self.assertEqual(ordinary.call_count,11)
        fallback.assert_called_once()
        record=json.loads((self.folder/'start-policy.json').read_text())
        self.assertEqual(record['path'],'recursive_seed_part')
        self.assertEqual(len(set(r['seed'] for r in record['attempts'])),12)
        self.assertEqual(fallback.call_args.args[4],.001)

    def test_failed_fallback_does_not_enter_chain(self):
        self.data.feasible=lambda labels,tier:False
        with patch.object(policy,'ORIGINAL',side_effect=policy.tree.BalanceError()),patch.object(policy.tree,'recursive_seed_part',return_value={0:0,1:1}):
            with self.assertRaisesRegex(ValueError,'Fallback partition'):
                policy.initialize(self.data,'compactness',4,self.root)
        self.assertEqual(json.loads((self.folder/'start-policy.json').read_text())['attempts'][-1]['status'],'failed')

    def test_real_pinned_fallback_is_feasible_before_first_trace(self):
        from test_protocol import fixture
        from protocol import Inputs
        from unittest.mock import patch
        import campaign
        with TemporaryDirectory() as tmp,patch.dict(policy.P,silhouette_size=128):
            base=Path(tmp)
            data=Inputs(fixture(base),base)
            target=base/'baseline';target.mkdir()
            with patch.object(policy,'ORIGINAL',side_effect=policy.tree.BalanceError()),policy.installed(target):
                campaign.run_chain(target,data,{'engineering':'start-test'},'baseline',4,100)
            record=json.loads((target/'chain-4/start-policy.json').read_text())
            self.assertEqual(record['path'],'recursive_seed_part')
            self.assertEqual(record['attempts'][-1]['status'],'accepted')
            first=target/'chain-4/00000100'
            with (first/'deltas.jsonl').open() as f:assignment=json.loads(f.readline())
            labels=np.asarray([assignment[str(i)] for i in range(len(data.ids))])
            data.audit_assignment(labels)
            self.assertTrue(data.feasible(labels,'baseline'))
            old=(target/'chain-4/start-policy.json').read_bytes()
            with patch.object(policy,'initialize',side_effect=AssertionError('must resume')),policy.installed(target):
                campaign.run_chain(target,data,{'engineering':'start-test'},'baseline',4,200)
            self.assertEqual((target/'chain-4/start-policy.json').read_bytes(),old)


class TexasControls(TestCase):
    def test_waits_for_certified_inputs_and_pins_valid_file(self):
        from texas_baseline_gate import accept_controls
        from protocol import digest
        with TemporaryDirectory() as temp:
            base=Path(temp);data=base/'data';inbox=base/'incoming'
            data.mkdir();inbox.mkdir()
            controls={'sources':{},'files':{}}
            self.assertFalse(accept_controls(data,controls,inbox))
            path=inbox/'county_returns.csv';path.write_text('county,pres2020_D\n48001,10\n')
            self.assertFalse(accept_controls(data,controls,inbox))
            evidence={'sha256':digest(path),'url':'https://www.sos.texas.gov/example.csv','retrieved':'2026-12-07'}
            (inbox/'county_returns.csv.receipt.json').write_text(json.dumps(evidence))
            self.assertTrue(accept_controls(data,controls,inbox))
            published=data/controls['sources']['county_returns']['file']
            self.assertEqual(digest(published),evidence['sha256'])
            path.write_text('changed')
            with self.assertRaisesRegex(ValueError,'hash mismatch'):accept_controls(data,controls,inbox)
