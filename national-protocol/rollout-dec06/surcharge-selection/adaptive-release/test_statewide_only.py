import unittest
import pandas as pd
from statewide_only import calibrate
from protocol import P

class FederalReturns(unittest.TestCase):
    def test_both_source_conventions(self):
        counties=pd.DataFrame({'D':[1000,3000]},index=['A','B'])
        for raw,coverage in [([1010.,3030.],'included'),([1000.,3000.],'excluded')]:
            b=pd.DataFrame(dict(D=raw,county=['A','B'],population=[9,5]))
            c=pd.DataFrame(dict(certified=[40],in_block_source=[coverage]),index=['D'])
            out,report=calibrate(b,counties,{'D':4040},c,P['vote_gate'],['D'])
            self.assertFalse(report['flags'])
            self.assertEqual(out.D.tolist(),[1010.,3030.])
            self.assertEqual([row['adjustment'] for row in report['factors']],[0.,0.])
    def test_bad_county_or_state_control(self):
        b=pd.DataFrame(dict(D=[500.,3500.],county=['A','B'],population=[1,1]))
        c=pd.DataFrame(dict(certified=[40],in_block_source=['excluded']),index=['D'])
        _,rep=calibrate(b,pd.DataFrame({'D':[1000,3000]},index=['A','B']),{'D':4041},c,P['vote_gate'],['D'])
        self.assertTrue(any('county change' in f for f in rep['flags']))
        self.assertTrue(any('statewide control' in f for f in rep['flags']))
