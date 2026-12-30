import unittest
from protocol import P
from tier_selection import decide

class Selection(unittest.TestCase):
    def rows(self):
        return [dict(state=s,weight=float(w),retained=20000,compactness=999 if s=='PA' else 1000,
                     counties=1000 if float(w)>=0.75 else 999,chains=list(range(8)))
                for w,states in P['completed_selection_states'].items() for s in states]
    def test_separate_thresholds(self):
        result=decide(self.rows(),P)
        self.assertEqual(result['weight'],0.75)
        self.assertEqual(set(result['infeasible']),{'PA/compactness'})
    def test_no_common_weight(self):
        rows=self.rows()
        for r in rows:
            if r['state']=='AL':r['counties']=1000 if r['weight']==1 else 999
        self.assertIsNone(decide(rows,P)['weight'])
    def test_missing_receipts(self):
        with self.assertRaises(ValueError):decide(self.rows()[:-1],P)
