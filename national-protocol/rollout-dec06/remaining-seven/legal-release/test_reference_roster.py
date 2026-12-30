import tempfile
import unittest
from pathlib import Path
import pandas as pd
from reference_roster import reference_rosters

class UnassignedReference(unittest.TestCase):
    def test_legal_footprint_and_compactness_use_distinct_rosters(self):
        units=pd.DataFrame({'district':['01','02','ZZ'],'population':[10,10,0]},index=['a','b','c'])
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'r.csv').write_text('unit_id,as_drawn,compactness_district\na,01,01\nb,02,02\nc,ZZ,01\n')
            control={'files':{'r.csv':'pinned'},'scoring_rosters':{'district':'r.csv'}}
            legal,labels=reference_rosters(units,'district',control,root,2)
            self.assertEqual(list(legal.index),['a','b'])
            self.assertEqual(list(labels),['01','02','01'])
            units.loc['c','population']=1
            with self.assertRaises(ValueError):reference_rosters(units,'district',control,root,2)
